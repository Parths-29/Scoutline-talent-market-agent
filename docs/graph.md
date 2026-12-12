# Scoutline StateGraph

The diagram below is generated from `build_graph().get_graph().draw_mermaid()` so it reflects the compiled node and route structure. The error-handler node is added by LangGraph for failed skill batches.

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__(<p>__start__</p>)
	intake_request(intake_request)
	assess_clarity(assess_clarity)
	clarify_with_user(clarify_with_user)
	plan_search(plan_search)
	approve_plan(approve_plan)
	fetch_agent(fetch_agent)
	tools(tools<hr/><small><em>__tools = search_jobs</em></small>)
	dedupe_and_evaluate(dedupe_and_evaluate)
	broaden_plan(broaden_plan)
	__error_handler__analyze_batch(__error_handler__analyze_batch)
	analyze_batch(analyze_batch)
	compute_stats(compute_stats)
	write_brief(write_brief)
	verify_brief(verify_brief)
	cancel_run(cancel_run)
	__end__(<p>__end__</p>)
	__start__ --> intake_request;
	analyze_batch --> compute_stats;
	approve_plan -.-> cancel_run;
	approve_plan -.-> fetch_agent;
	assess_clarity -.-> clarify_with_user;
	assess_clarity -.-> plan_search;
	broaden_plan --> fetch_agent;
	clarify_with_user --> assess_clarity;
	compute_stats --> write_brief;
	dedupe_and_evaluate -.-> analyze_batch;
	dedupe_and_evaluate -.-> broaden_plan;
	dedupe_and_evaluate -.-> compute_stats;
	fetch_agent -.-> dedupe_and_evaluate;
	fetch_agent -.-> tools;
	intake_request --> assess_clarity;
	plan_search --> approve_plan;
	tools --> fetch_agent;
	verify_brief -. &nbsp;end&nbsp; .-> __end__;
	verify_brief -.-> write_brief;
	write_brief --> verify_brief;
	cancel_run --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc

```

## Flow in plain language

1. Intake normalizes the request, selects a currency, and initializes run counters.
2. The clarity judge either proceeds or pauses for specific answers, then resumes on the same checkpointed thread.
3. The planner proposes a bounded search and waits for approval or a validated human edit.
4. The fetch agent calls the jobs tool in a bounded loop. The tool stores postings in state and returns only a short summary to the model.
5. Deterministic deduplication and relevance filtering decide whether to broaden. The two fixed broadening steps first relax seniority/work mode and add title variants, then widen geography (for Bangalore this becomes Karnataka) and date range. Python pages every approved title/location combination, subject to the per-run posting and provider-call caps.
6. Relevant postings fan out to batch workers. Each batch extracts dictionary skills before long-tail skills; LangGraph retries failures and routes an exhausted batch to a diagnostic handler so siblings can still finish.
7. Python computes market statistics, then the brief writer drafts from those statistics and run context. A no-data run skips the LLM writer and creates a cautious Low-confidence brief.
8. The verifier checks IDs, counts, confidence, and pay band. It permits one repair draft and records any remaining issues as caveats.

Invoke the graph with `config={"configurable": {"thread_id": thread_id}}`. Resume a pause with `Command(resume=value)` using that same thread ID.
