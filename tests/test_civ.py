import random

import pytest

from civ.chunking import MAX_CHARS, chunk_page
from civ.ingest import slug_of
from pathlib import Path


def _random_page(seed: int) -> str:
    rng = random.Random(seed)
    words = ["heat", "violation", "tenant", "HPD", "boiler", "Queens", "§ 27-2029"]
    paras = []
    for _ in range(rng.randint(1, 15)):
        sents = [" ".join(rng.choices(words, k=rng.randint(3, 40))) + "." for _ in range(rng.randint(1, 12))]
        paras.append(" ".join(sents))
    paras.append("x" * rng.randint(0, 3000))  # an unbroken run longer than MAX_CHARS
    return ("\n\n" + " " * rng.randint(0, 2) + "\n").join(paras)


@pytest.mark.parametrize("seed", range(50))
def test_chunk_offsets_slice_back_to_text(seed):
    page = _random_page(seed)
    chunks = chunk_page(page)
    for c in chunks:
        assert page[c.start:c.end] == c.text
    starts = [c.start for c in chunks]
    assert starts == sorted(starts)
    # No content lost: every non-whitespace character is inside some chunk.
    covered = set()
    for c in chunks:
        covered.update(range(c.start, c.end))
    assert all(i in covered for i, ch in enumerate(page) if not ch.isspace())


@pytest.mark.parametrize("seed", range(30))
@pytest.mark.parametrize("overlap", [0, 180, 600])
def test_chunk_overlap_bounds_and_progress(seed, overlap):
    page = _random_page(seed)
    chunks = chunk_page(page, overlap_chars=overlap)
    for a, b in zip(chunks, chunks[1:]):
        assert page[b.start:b.end] == b.text
        assert a.start < b.start and a.end < b.end          # always moves forward
        assert max(0, a.end - b.start) <= overlap            # overlap within budget
    if overlap == 0:
        assert all(a.end <= b.start for a, b in zip(chunks, chunks[1:]))


def test_overlap_repeats_trailing_sentence():
    sents = [f"Sentence number {i} is about heat." for i in range(80)]
    page = " ".join(sents)
    chunks = chunk_page(page, max_chars=400, overlap_chars=100)
    assert len(chunks) > 2
    for a, b in zip(chunks, chunks[1:-1]):
        shared = page[b.start:a.end]
        assert shared and shared.rstrip().endswith(".")       # overlap is whole sentences


def test_overlap_must_be_smaller_than_chunk():
    with pytest.raises(ValueError):
        chunk_page("text.", max_chars=100, overlap_chars=100)


def test_chunks_respect_max_except_merged_tail():
    page = "\n\n".join(["word " * 100] * 10)
    chunks = chunk_page(page)
    assert all(len(c.text) <= MAX_CHARS for c in chunks[:-1])


def test_empty_page_has_no_chunks():
    assert chunk_page("  \n\n ") == []


def test_slug_of_corpus_filename():
    assert slug_of(Path("hpd_15 – A&E tenants left in the cold, Astoria (Queens Ledger).docx")) == "hpd_15"


from civ import tools
from civ.pricing import claude_equiv_cost


def test_claude_equiv_cost_uses_haiku_tiers():
    assert claude_equiv_cost(100_000, 0) == pytest.approx(0.01)     # <=100K prompt: $0.10/M
    assert claude_equiv_cost(0, 1_000_000) == pytest.approx(0.50)
    assert claude_equiv_cost(200_000, 0) == pytest.approx(0.10)  # >100K prompt: $0.50/M
    assert claude_equiv_cost(10_000, 2_000, model="claude-sonnet-5-5") == pytest.approx(0.04)


FAKE_META = {"heat_complaints.count": {}, "hpd_violations.count": {},
             "community_districts.name": {}, "heat_complaints.created_date": {}}


def test_build_cube_query_rejects_unknown_members(monkeypatch):
    monkeypatch.setattr(tools.cube, "meta", lambda: FAKE_META)
    with pytest.raises(ValueError, match="hpd_violations.made_up"):
        tools.build_cube_query(measures=["hpd_violations.made_up"])


def test_build_cube_query_translates_time_dimension(monkeypatch):
    monkeypatch.setattr(tools.cube, "meta", lambda: FAKE_META)
    q = tools.build_cube_query(
        measures=["heat_complaints.count", "hpd_violations.count"],
        dimensions=["community_districts.name"],
        time_dimension={"dimension": "heat_complaints.created_date",
                        "date_range": ["2025-10-01", "2026-05-31"], "granularity": "month"},
    )
    assert q["timeDimensions"] == [{"dimension": "heat_complaints.created_date",
                                    "dateRange": ["2025-10-01", "2026-05-31"], "granularity": "month"}]
    assert q["limit"] == tools.MAX_ROWS


def test_build_cube_query_passes_order_and_set_filters(monkeypatch):
    meta = {**FAKE_META, "building_profiles.address": {}, "building_profiles.shed_active_days": {},
            "building_profiles.owner": {}}
    monkeypatch.setattr(tools.cube, "meta", lambda: meta)
    q = tools.build_cube_query(
        dimensions=["building_profiles.address"],
        filters=[{"member": "building_profiles.shed_active_days", "operator": "gte", "values": ["730"]},
                 {"member": "building_profiles.owner", "operator": "set", "values": ["ignored"]}],
        order=[{"member": "building_profiles.shed_active_days", "direction": "desc"}],
    )
    assert q["measures"] == []
    assert q["filters"][1] == {"member": "building_profiles.owner", "operator": "set"}
    assert q["order"] == [["building_profiles.shed_active_days", "desc"]]


def test_build_cube_query_validates_order_members_and_needs_a_member(monkeypatch):
    monkeypatch.setattr(tools.cube, "meta", lambda: FAKE_META)
    with pytest.raises(ValueError, match="made_up"):
        tools.build_cube_query(measures=["heat_complaints.count"],
                               order=[{"member": "heat_complaints.made_up", "direction": "asc"}])
    with pytest.raises(ValueError, match="at least one"):
        tools.build_cube_query()


def test_datasets_for_sql_reads_source_tables():
    generated = ('FROM (SELECT * FROM public.src_311 WHERE complaint_type = \'HEAT/HOT WATER\') AS "h" LEFT JOIN public.community_districts AS "d" '
                 'ON 1=1 ... FROM public.src_pluto AS "p" ... public.src_census_tract_pop p '
                 'LEFT JOIN public.src_tract_cdta e')
    assert tools.datasets_for_sql(generated) == ["311", "census_acs5", "pluto", "tract_cdta"]
    assert "census_dec2020" in tools.datasets_for_sql(generated + " WHERE p.source = '2020/dec/pl:P1_001N'")


@pytest.mark.parametrize("raw,expected", [("1234", 1234), ("-555555555", 0), ("-222222222", None),
                                          ("-666666666", None), (None, None), ("12.0", 12)])
def test_parse_acs_moe_sentinels(raw, expected):
    from civ.census import parse_moe
    assert parse_moe(raw) == expected


def test_remote_cube_refuses_the_published_dev_secret(monkeypatch):
    from civ import config, cube
    monkeypatch.setattr(config, "CUBEJS_API_SECRET", config.DEV_CUBE_SECRET)
    monkeypatch.setattr(config, "CUBE_URL", "http://localhost:4000")
    assert "Authorization" in cube._headers()          # local Docker Cube: the dev secret is fine
    monkeypatch.setattr(config, "CUBE_URL", "https://cube.example.com")
    with pytest.raises(RuntimeError, match="CUBEJS_API_SECRET"):
        cube._headers()
    monkeypatch.setattr(config, "CUBEJS_API_SECRET", "a-private-secret")
    assert "Authorization" in cube._headers()


class _FakeCompletions:
    """Replays scripted model messages, recording nothing."""
    def __init__(self, messages):
        self.messages = list(messages)

    def create(self, **kwargs):
        from types import SimpleNamespace
        msg, finish = self.messages.pop(0)
        return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason=finish)],
                               usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1))


def _msg(content, tool_calls=None, finish="stop"):
    from openai.types.chat import ChatCompletionMessage
    return ChatCompletionMessage(role="assistant", content=content, tool_calls=tool_calls), finish


def _fake_agent(monkeypatch, messages):
    from types import SimpleNamespace
    from civ import agent
    fake = _FakeCompletions(messages)
    monkeypatch.setattr(agent, "_client", lambda: SimpleNamespace(chat=SimpleNamespace(completions=fake)))
    monkeypatch.setattr(agent, "_log_call", lambda *a, **k: {"input_tokens": 1, "output_tokens": 1,
                                                            "claude_equiv_usd": 0, "provider_usd": 0})
    monkeypatch.setattr(agent, "_log_tool", lambda *a, **k: None)
    return agent


def test_answer_written_alongside_a_tool_call_is_kept_when_the_last_message_is_empty(monkeypatch, test_db_url):
    from openai.types.chat import ChatCompletionMessageToolCall
    offer = ChatCompletionMessageToolCall(id="c1", type="function", function={
        "name": "offer_dashboard", "arguments": '{"issue_title": "Sheds in Astoria"}'})
    agent = _fake_agent(monkeypatch, [_msg("Four buildings match [M1].", [offer]), _msg("")])
    result = agent.run("system", "q", None, [], lambda *a: {})
    assert result["answer"] == "Four buildings match [M1]."
    assert [o["issue_title"] for o in result["offers"]] == ["Sheds in Astoria"]


def test_answer_cut_off_at_the_token_limit_says_so(monkeypatch, test_db_url):
    agent = _fake_agent(monkeypatch, [_msg("Gary Wollan heads 28 buildings, and so one person's", finish="length")])
    result = agent.run("system", "q", None, [], lambda *a: {})
    assert result["answer"].endswith(agent.CUT_OFF_NOTE)
    assert result["answer"].startswith("Gary Wollan heads 28 buildings")
