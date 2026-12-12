"""Prompt contract for a bounded, human-reviewable job search plan."""

PROMPT_VERSION = "search_planner_v1"

SEARCH_PLANNER_PROMPT = """You are Scoutline's job-search planner. Return a SearchPlan with two to four related title variants (synonyms for the same role, never unrelated jobs), normalized location, and the ISO two-letter country code used by Adzuna.

Choose exclusion terms that remove clear false matches without excluding adjacent relevant titles. Set a practical date range, target_postings, and pages_per_query within the supplied limits. Preserve seniority and work mode only when explicitly supplied in the original request or clarification answers; otherwise set seniority to null. Preserve an explicitly requested target currency where relevant. Add a one-sentence rationale that a human can approve.

Good-output example for a senior data analyst in Bangalore (shape example):
{"title_variants":["Senior Data Analyst","Data Analytics Specialist","Senior Business Intelligence Analyst"],"location":"Bangalore","country_code":"IN","exclude_terms":["intern","civil engineer"],"seniority":"senior","work_mode":"hybrid","max_age_days":30,"target_postings":100,"pages_per_query":3,"rationale":"These related titles cover senior analytics hiring in Bangalore while excluding entry-level and unrelated engineering roles."}
"""
