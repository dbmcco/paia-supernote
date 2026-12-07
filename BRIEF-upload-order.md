# The uploader deletes his notebook before the new copy is in place (Claude's brief, 7 Dec)

Found this morning by the intent-command agent (`~/projects/personal/intent-command-v2/BRIEF-supernote-monday.md`, change 064). `uploader.py`'s upload path deletes the cloud notebook **before** the finish call that links the new file. At 05:58 a finish failed with `403 CSRF_TOKEN_EXPIRED`, and the cloud was left with **no Mgmt.note at all**. It was restored from the service's own backup. Any expired token or killed process at that moment loses his notebook in the cloud. That's his real data.

1. **Fix the order at the root:** upload and finish the new file first, verify it, and only then remove the old one. If the cloud API can't hold two files of one name, upload under a temporary name, verify it, then swap. Whatever the API allows, at no point should the cloud hold zero copies. Refresh the CSRF token before the finish call, not after a 403.
2. **Test it first:** a test where finish fails after upload must leave the old notebook in the cloud. Use the existing contract tests (`tests/integration/test_cloud_change_contract.py` in the review copy shows the shape).
3. **Second finding to check:** the append's rewrite shrank Mgmt.note from 13.8 MB to 3.6 MB with every page hash identical. Find out what the serializer drops. If it's anything he'd see on the device (templates, links, layers, handwriting-recognition data), that's data loss too. Fix it the same way.
- Keep the backups as they are. Don't touch his notebooks beyond what the tests need; use a test notebook for live checks.

Report at the end of this file, ending with the standalone line: UPLOAD SAFE
