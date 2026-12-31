-- Existing exports remain in D1. New B2 exports store only their SHA-256 in D1.
ALTER TABLE verification_exports ADD COLUMN storage_backend TEXT NOT NULL DEFAULT 'd1'
  CHECK (storage_backend IN ('d1', 'b2'));
