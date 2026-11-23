"""FastAPI service for Civ Memory document retrieval."""

import os
from contextlib import closing

import psycopg2
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from openai import OpenAI, OpenAIError
from pydantic import BaseModel, Field


load_dotenv()

EMBEDDING_MODEL = "text-embedding-3-small"

app = FastAPI(
    title="Civ Memory API",
    version="0.1.0",
    description="Semantic document search for Queens civic records.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:5173"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


class SearchRequest(BaseModel):
    """A natural-language question to search against the document corpus."""

    question: str = Field(min_length=3, max_length=2_000)
    limit: int = Field(default=5, ge=1, le=10)


class SearchResult(BaseModel):
    """One semantically relevant document chunk."""

    id: int
    document_name: str | None
    source: str | None
    content: str
    similarity: float


class SearchResponse(BaseModel):
    """Search results and the original user question."""

    question: str
    results: list[SearchResult]


def get_database_url() -> str:
    """Return the Neon connection string without exposing it in responses."""
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise HTTPException(status_code=500, detail="DATABASE_URL is not configured.")
    return database_url


def vector_literal(values: list[float]) -> str:
    """Convert an embedding to pgvector's text representation."""
    return "[" + ",".join(str(value) for value in values) + "]"


def create_query_embedding(question: str) -> str:
    """Create a 1536-dimensional query embedding with the OpenAI API."""
    if not os.getenv("OPENAI_API_KEY"):
        raise HTTPException(status_code=500, detail="OPENAI_API_KEY is not configured.")

    try:
        response = OpenAI().embeddings.create(
            model=EMBEDDING_MODEL,
            input=question,
        )
    except OpenAIError as error:
        raise HTTPException(
            status_code=502,
            detail="The embedding service could not process this question.",
        ) from error

    embedding = response.data[0].embedding
    if len(embedding) != 1536:
        raise HTTPException(status_code=500, detail="Unexpected embedding dimensions.")

    return vector_literal(embedding)


@app.get("/health")
def health_check() -> dict[str, str]:
    """Confirm that the API can read from Neon."""
    try:
        with closing(psycopg2.connect(get_database_url())) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
    except psycopg2.Error as error:
        raise HTTPException(status_code=503, detail="Neon is unavailable.") from error

    return {"status": "ok", "database": "connected"}


@app.post("/search", response_model=SearchResponse)
def search_documents(request: SearchRequest) -> SearchResponse:
    """Return the most semantically similar evidence from document_chunks."""
    query_vector = create_query_embedding(request.question)

    try:
        with closing(psycopg2.connect(get_database_url())) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT
                        id,
                        document_name,
                        source,
                        content,
                        1 - (embedding <=> %s::vector) AS similarity
                    FROM document_chunks
                    ORDER BY embedding <=> %s::vector
                    LIMIT %s
                    """,
                    (query_vector, query_vector, request.limit),
                )
                rows = cursor.fetchall()
    except psycopg2.Error as error:
        raise HTTPException(status_code=503, detail="Neon search is unavailable.") from error

    results = [
        SearchResult(
            id=row[0],
            document_name=row[1],
            source=row[2],
            content=row[3],
            similarity=float(row[4]),
        )
        for row in rows
    ]

    return SearchResponse(question=request.question, results=results)
