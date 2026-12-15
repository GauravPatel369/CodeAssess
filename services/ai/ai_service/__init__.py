"""AI service: code review, hints, and the AI audit ledger.

Owns ``ai_interactions``. Entirely optional by design: if this service is down,
submissions are still graded and scored. The test cases decide every score;
AI output is never in the scoring path.
"""
