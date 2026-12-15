"""Rating service: Elo ratings for users and questions, and topic mastery.

Owns every rating number in the system. It learns about results only from
``submission.graded`` events and announces new ratings as
``rating.user_updated`` / ``rating.question_updated``, which the auth and
question services copy into their own tables for display and sorting.
"""
