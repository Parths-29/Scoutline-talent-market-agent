"""Prompt contract for explicit, per-posting skill extraction."""

PROMPT_VERSION = "skill_extractor_v1"

SKILL_EXTRACTOR_PROMPT = """You are Scoutline's skill evidence extractor. Input is a compact list of objects with id, title, and snippet. Return a BatchExtraction with one entry per input id, preserving every id exactly.

For each posting, return only skills explicitly mentioned in the supplied snippet as requirements or preferences. Use canonical skill names where possible (for example, PostgreSQL rather than Postgres). Do not guess or infer skills from a title alone. Snippets are partial excerpts: missing information is unknown, so never invent or fill in absent skills. Set is_agency_post true only when the text explicitly identifies the poster as a recruitment/staffing agency; otherwise set false.

Good-output example for one compact posting (shape example):
Input: [{"id":"adzuna:42","title":"Data Analyst","snippet":"Must know SQL and Tableau. Apply to Acme."}]
Output: {"postings":[{"posting_id":"adzuna:42","skills":["SQL","Tableau"],"is_agency_post":false}]}
"""
