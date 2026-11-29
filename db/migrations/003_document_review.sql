-- Existing documents retain their current search behaviour; 'legacy' does not
-- assert that those documents have been reviewed. Run once before deploying
-- the document upload/review code to an existing database.
ALTER TABLE documents ADD COLUMN IF NOT EXISTS review_status TEXT NOT NULL DEFAULT 'legacy';
ALTER TABLE documents ADD COLUMN IF NOT EXISTS reviewed_by TEXT;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'documents'::regclass
                 AND conname = 'documents_review_status_check') THEN
    ALTER TABLE documents ADD CONSTRAINT documents_review_status_check
      CHECK (review_status IN ('legacy', 'pending', 'approved'));
  END IF;
END $$;
