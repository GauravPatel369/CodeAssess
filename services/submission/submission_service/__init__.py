"""Submission service: accepts answers and grades them.

Owns ``submissions`` and ``submission_results``. The grading queue is still the
submissions table itself (``FOR UPDATE SKIP LOCKED``), exactly as in the
monolith: it is internal to this service, so it gains nothing from a broker.
What changed is what happens after a grade: instead of calling the rating and
AI code directly, the grader writes a ``submission.graded`` event to the
outbox in the same transaction as the grade.
"""
