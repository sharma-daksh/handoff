r"""
multiagent_system.py

A real multi-agent workflow built with LangGraph, LangChain, and DuckDuckGo Search —
extending the patterns from the KodeKloud LangGraph/MCP labs into a true
supervisor -> subagent architecture.

ARCHITECTURE
------------
                    +----------------+
                    |   SUPERVISOR   |   LLM decides which subagent to call next
                    +----------------+
                       /    |    \
                      v     v     v
              +----------+ +--------+ +--------+
              |RESEARCHER| |ANALYST | | WRITER |   (each its own subgraph)
              +----------+ +--------+ +--------+
                      \     |     /
                       v    v    v
                    +----------------+
                    |   SUPERVISOR   |   checks if enough info to finish
                    +----------------+
                             |
                             v
                          FINISH

Each subagent (Researcher, Analyst, Writer) is its OWN compiled StateGraph
(a real subgraph with its own nodes/edges/state), not just a function or a
routed tool node. The Supervisor graph treats each compiled subgraph as a
single callable node. This is the actual "multi-agent" pattern (as opposed
to single-agent tool routing, which is what the earlier LangGraph lab covered).

WHY THIS MATTERS FOR A REAL JOB
--------------------------------
- Supervisor pattern = how you'd decompose a multi-part feature (e.g. "research
  competitor pricing, compute our margin impact, and draft a summary memo")
  into independently testable, independently deployable agents.
- Each subagent has its own scoped state/tools, so failures are isolated and
  agents can be swapped, mocked, or improved independently.
- The supervisor's routing loop mirrors how you'd orchestrate real background
  agents/subagents in an AI coding tool (e.g. Cursor's agent delegating a
  "search" step vs a "codegen" step vs a "review" step).
"""

import os
import operator
import re
import warnings
from typing import TypedDict, Annotated, Sequence, Literal

# Ollama's HTTP client sometimes leaves a socket open on shutdown — harmless,
# just noisy. Silence it so it doesn't clutter the output.
warnings.filterwarnings("ignore", category=ResourceWarning)

from dotenv import load_dotenv

load_dotenv()  # reads variables from a .env file in the same folder, if present

from langgraph.graph import StateGraph, END
from langchain_ollama import ChatOllama
from ddgs import DDGS

# ---------------------------------------------------------------------------
# LLM setup — local Ollama model instead of a hosted API.
# ---------------------------------------------------------------------------
llm = ChatOllama(
    base_url=os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434"),
    model=os.environ.get("OLLAMA_MODEL", "optimized-model:latest"),
    temperature=0,
)


# ---------------------------------------------------------------------------
# Context-size instrumentation: every call to the local model logs an
# approximate token count for the prompt it just sent. This is the easiest
# way to see, in real time, how close you are to your Modelfile's num_ctx
# limit — see the README section "How to identify this workflow's context
# usage" for the full explanation.
# ---------------------------------------------------------------------------
def _approx_tokens(text: str) -> int:
    # Rough heuristic: ~4 characters per token for English text. Not exact,
    # but good enough to spot when a prompt is getting dangerously large.
    return len(text) // 4


def llm_invoke(prompt: str, label: str):
    est_tokens = _approx_tokens(prompt)
    print(f"    [context] {label}: prompt ~{len(prompt)} chars / ~{est_tokens} tokens")
    return llm.invoke(prompt)


# ---------------------------------------------------------------------------
# Shared top-level state passed between the supervisor and every subagent
# ---------------------------------------------------------------------------
class AgentState(TypedDict):
    task: str  # the original user request
    research_notes: str  # filled in by the Researcher subagent
    calculations: str  # filled in by the Analyst subagent
    final_answer: str  # filled in by the Writer subagent
    next: str  # supervisor's routing decision
    history: Annotated[Sequence[str], operator.add]  # audit trail of agent actions


# ===========================================================================
# SUBAGENT 1: RESEARCHER  (its own mini state + graph = a real subgraph)
# ===========================================================================
class ResearchState(TypedDict):
    task: str
    research_notes: str


def research_search_node(state: ResearchState) -> dict:
    ddgs = DDGS()
    results = ddgs.text(state["task"], max_results=4)
    combined = "\n".join(f"- {r['title']}: {r['body']}" for r in results)
    print(f"    [debug] Raw DDGS results:\n{combined}\n")
    return {"research_notes": combined}


def research_summarize_node(state: ResearchState) -> dict:
    prompt = (
        f"Summarize these search results into 3-5 concise, "
        f"factual bullet points relevant to: '{state['task']}'.\n\n"

        f"STRICT FACTUAL GROUNDING:\n"
        f"Use only information explicitly present in the search results.\n"
        f"Never invent prices, specifications, or recommendations.\n\n"

        f"IMPORTANT NUMERICAL PRESERVATION:\n"
        f"Extract and preserve ALL relevant prices, numerical ranges, "
        f"percentages, benchmarks and quantities.\n"
        f"Preserve their exact values and units.\n"
        f"If multiple price tiers exist, list every tier separately.\n"
        f"Do not omit numerical information relevant to the task.\n"
        f"Do not treat an approximate price as an exact price.\n"
        f"If information is missing, explicitly state that it was not found.\n\n"

        f"Raw results:\n{state['research_notes']}"
    )

    summary = llm_invoke(prompt, "Researcher.summarize").content
    print(f"    [debug] Researcher summary:\n{summary}\n")
    return {"research_notes": summary}


def build_researcher_subagent():
    graph = StateGraph(ResearchState)
    graph.add_node("search", research_search_node)
    graph.add_node("summarize", research_summarize_node)
    graph.set_entry_point("search")
    graph.add_edge("search", "summarize")
    graph.add_edge("summarize", END)
    return graph.compile()


researcher_subagent = build_researcher_subagent()


def researcher_node(state: AgentState) -> dict:
    """Wraps the compiled researcher subgraph as a single node in the supervisor graph."""
    result = researcher_subagent.invoke({"task": state["task"], "research_notes": ""})
    return {
        "research_notes": result["research_notes"],
        "history": [
            f"[Researcher] gathered notes: {result['research_notes'][:120]}..."
        ],
    }


# ===========================================================================
# SUBAGENT 2: ANALYST  (own subgraph — classifies + solves quantitative asks)
# ===========================================================================
class AnalystState(TypedDict):
    task: str
    research_notes: str
    calculations: str


def analyst_solve_node(state: AnalystState) -> dict:
    prompt = (
        "You are a quantitative analyst.\n\n"

        f"Task:\n{state['task']}\n\n"
        f"Research findings:\n"
        f"{state.get('research_notes') or 'None provided.'}\n\n"

        "Calculate all requested quantities using the available data.\n\n"

        "RULES:\n"
        "1. Use only numerical values available in the task or findings.\n"
        "2. If multiple price tiers exist, calculate each separately.\n"
        "3. Never invent a missing price or treat an estimate as exact.\n"
        "4. Show the arithmetic and units clearly.\n"
        "5. If information is insufficient, explain exactly what is missing.\n"
        "6. Do not skip calculations merely because there are multiple scenarios.\n\n"

        "Return the calculations in a structured format."
    )

    answer = llm_invoke(prompt, "Analyst.solve").content
    print(f"    [debug] Analyst calculations:\n{answer}\n")
    return {"calculations": answer}


def build_analyst_subagent():
    graph = StateGraph(AnalystState)
    graph.add_node("solve", analyst_solve_node)
    graph.set_entry_point("solve")
    graph.add_edge("solve", END)
    return graph.compile()


analyst_subagent = build_analyst_subagent()


def analyst_node(state: AgentState) -> dict:
    result = analyst_subagent.invoke(
        {
            "task": state["task"],
            "research_notes": state.get("research_notes", ""),
            "calculations": "",
        }
    )
    return {
        "calculations": result["calculations"],
        "history": [f"[Analyst] computed: {result['calculations'][:120]}..."],
    }


# ===========================================================================
# SUBAGENT 3: WRITER  (own subgraph — synthesizes final deliverable)
# ===========================================================================
class WriterState(TypedDict):
    task: str
    research_notes: str
    calculations: str
    final_answer: str


def writer_draft_node(state: WriterState) -> dict:
    prompt = (
        f"You are a factual technical writer.\n\n"
        f"Write a clear, well-organized final answer to this task:\n"
        f"{state['task']}\n\n"

        f"Research findings:\n"
        f"{state.get('research_notes', 'None')}\n\n"

        f"Calculations:\n"
        f"{state.get('calculations', 'None')}\n\n"

        f"STRICT FACTUAL GROUNDING:\n"
        f"Use ONLY information explicitly provided in the research "
        f"findings and calculations.\n"
        f"Never invent prices, specifications, recommendations, "
        f"rankings, comparisons, or performance claims.\n"
        f"Do not infer conclusions that are not supported by the "
        f"provided information.\n"
        f"If requested information is missing, explicitly state "
        f"that it was not available in the provided findings.\n"
        f"Do not treat a source title mentioning a comparison as "
        f"evidence of the actual comparison results.\n\n"

        f"IMPORTANT:\n"
        f"Preserve numerical values and units exactly.\n"
        f"Do not recompute totals or invent missing calculations.\n"
        f"If calculations are missing but the task requires "
        f"mathematics, explicitly state that.\n\n"

        f"Combine the available information into a single "
        f"cohesive response."
    )

    draft = llm_invoke(prompt, "Writer.draft").content
    return {"final_answer": draft}


def build_writer_subagent():
    graph = StateGraph(WriterState)
    graph.add_node("draft", writer_draft_node)
    graph.set_entry_point("draft")
    graph.add_edge("draft", END)
    return graph.compile()


writer_subagent = build_writer_subagent()


def writer_node(state: AgentState) -> dict:
    result = writer_subagent.invoke(
        {
            "task": state["task"],
            "research_notes": state.get("research_notes", ""),
            "calculations": state.get("calculations", ""),
            "final_answer": "",
        }
    )
    return {
        "final_answer": result["final_answer"],
        "history": [
            f"[Writer] produced final answer ({len(result['final_answer'])} chars)."
        ],
    }


# ===========================================================================
# SUPERVISOR: routes between subagents, decides when the task is complete
# ===========================================================================
ROUTES = ["researcher", "analyst", "writer", "finish"]


# Keywords that signal the task needs real arithmetic, not just prose.
# If any of these appear in the task text and the Analyst hasn't run yet,
# we force a detour through Analyst before Writer — regardless of what the
# supervisor model decides. Smaller local models frequently skip Analyst
# and have the Writer improvise math inline instead, which is exactly how
# hallucinated units (e.g. "$188B" instead of "$188,000") creep in.
CALCULATION_KEYWORDS = [
    "calculate",
    "total cost",
    "total price",
    "sales tax",
    "interest",
    "monthly payment",
    "%",
    "percent",
    "sum",
    "multiply",
    "budget",
]


def _task_needs_calculation(task: str) -> bool:
    task_lower = task.lower()

    return any(
        re.search(rf"\b{re.escape(keyword)}\b", task_lower)
        for keyword in CALCULATION_KEYWORDS
        if keyword != "%"
    ) or "%" in task_lower

def _task_needs_research(task: str) -> bool:
    task_lower = task.lower()

    no_search_phrases = [
        "do not use the web",
        "don't use the web",
        "do not search",
        "don't search",
        "no web search",
    ]

    if any(phrase in task_lower for phrase in no_search_phrases):
        return False

    keywords = [
        "research",
        "search",
        "find",
        "look up",
        "latest",
        "current",
        "market",
    ]

    return any(
        re.search(rf"\b{re.escape(word)}\b", task_lower)
        for word in keywords
    )

def supervisor_node(state: AgentState) -> dict:
    prompt = (
        "You are a supervisor orchestrating three subagents: "
        "'researcher' (web search), 'analyst' (calculations/quant reasoning), "
        "and 'writer' (final synthesis).\n\n"

        f"Task: {state['task']}\n\n"
        f"Research notes so far: {state.get('research_notes') or 'none'}\n"
        f"Calculations so far: {state.get('calculations') or 'none'}\n"
        f"Final answer so far: {state.get('final_answer') or 'none'}\n\n"

        "Decide the SINGLE next step. Respond with exactly one word from: "
        "researcher, analyst, writer, finish.\n"

        "Rules:\n"
        "1. Call researcher first if external information is required "
        "and research has not been completed.\n"
        "2. Call analyst if calculations are required and have not been completed.\n"
        "3. Call writer once all required research and calculations are available.\n"
        "4. Call finish once a final answer exists."
    )

    raw = llm_invoke(prompt, "Supervisor.route").content

    cleaned = re.sub(
        r"<think>.*?</think>",
        "",
        raw,
        flags=re.DOTALL
    ).strip().lower()

    raw_decision = next(
        (
            route for route in ROUTES
            if re.search(rf"\b{route}\b", cleaned)
        ),
        "writer"
    )

    # Determine task requirements
    needs_research = _task_needs_research(state["task"])
    needs_calculation = _task_needs_calculation(state["task"])

    # Deterministic routing guards
    if state.get("final_answer"):
        decision = "finish"

    elif needs_research and not state.get("research_notes"):
        decision = "researcher"

    elif needs_calculation and not state.get("calculations"):
        decision = "analyst"

    else:
        decision = "writer"

    # Record actual routing and any model override
    history_entries = [
        f"[Supervisor] routing to -> {decision}"
    ]

    if decision != raw_decision:
        history_entries.append(
            f"[Supervisor] (model suggested '{raw_decision}', "
            f"overridden by guard)"
        )

    warning = _track_and_warn(decision)

    if warning:
        history_entries.append(warning)
        print(warning)

    return {
        "next": decision,
        "history": history_entries
    }

def route_decision(
    state: AgentState,
) -> Literal["researcher", "analyst", "writer", "finish"]:
    """
    supervisor_node already applies the override rules and stores the final,
    corrected decision in state['next'] — this just reads it back for
    LangGraph's conditional edge. Kept as a separate function for clarity
    and in case future routing logic needs graph-level (not node-level)
    context.
    """
    return state["next"]


# ---------------------------------------------------------------------------
# Loop-safety tracking: warn (not crash) if the supervisor keeps re-routing
# to the same subagent, which usually means the model is stuck / confused
# rather than making real progress. This is separate from LangGraph's hard
# recursion_limit — it gives you an early, readable signal in the trace
# instead of only finding out via a RecursionError at the very end.
# ---------------------------------------------------------------------------
_route_counts: dict[str, int] = {}
LOOP_WARNING_THRESHOLD = 3


def _track_and_warn(decision: str) -> str | None:
    _route_counts[decision] = _route_counts.get(decision, 0) + 1
    if _route_counts[decision] >= LOOP_WARNING_THRESHOLD:
        return (
            f"[WARNING] Supervisor has routed to '{decision}' "
            f"{_route_counts[decision]} times — possible loop. Check the "
            f"model's routing prompt or lower recursion_limit for a faster fail."
        )
    return None


# ===========================================================================
# BUILD THE TOP-LEVEL SUPERVISOR GRAPH
# ===========================================================================
def build_supervisor_graph():
    graph = StateGraph(AgentState)

    graph.add_node("supervisor", supervisor_node)
    graph.add_node("researcher", researcher_node)
    graph.add_node("analyst", analyst_node)
    graph.add_node("writer", writer_node)

    graph.set_entry_point("supervisor")

    graph.add_conditional_edges(
        "supervisor",
        route_decision,
        {
            "researcher": "researcher",
            "analyst": "analyst",
            "writer": "writer",
            "finish": END,
        },
    )

    # every subagent reports back to the supervisor for the next routing decision
    graph.add_edge("researcher", "supervisor")
    graph.add_edge("analyst", "supervisor")
    graph.add_edge("writer", "supervisor")

    return graph.compile()


if __name__ == "__main__":
    import sys

    app = build_supervisor_graph()

    # A few test tasks exercising different routing paths:
    #   research-only:      no math needed, Analyst should be skipped
    #   research+math:      original task — mixes research + a simple calc
    #   analyst-forcing:    explicit, unambiguous math with no research needed,
    #                       so you can confirm the Analyst subagent fires
    TEST_TASKS = {
        "research": (
            "Research the hardware parts needed for local AI workflows in 2026. "
            "Find the average price of a desktop computer that can run these agents. "
            "Write a short summary of your findings."
        ),
        "mixed": (
            "Research the price of a desktop computer for local AI agents in 2026. "
            "Calculate the total cost for a team of 8 computers. "
            "Include a 9% sales tax in your total. "
            "Write a short memo recommending whether the company should buy them."
        ),
        "analyst": (
            "A business buys a local AI desktop computer for $4,500. "
            "They finance it over 12 months at 5% simple annual interest. "
            "Calculate the total interest paid and the monthly payment amount. "
            "Write a short memo explaining these numbers. "
            "Do not use the web to search for any figures."
        ),
    }

    task_key = sys.argv[1] if len(sys.argv) > 1 else "mixed"
    task = TEST_TASKS.get(task_key, TEST_TASKS["mixed"])
    print(f"Running task: '{task_key}'\n")

    final_state = app.invoke(
        {
            "task": task,
            "research_notes": "",
            "calculations": "",
            "final_answer": "",
            "next": "",
            "history": [],
        },
        config={"recursion_limit": 15},
    )

    print("\n===== AGENT TRACE =====")
    for step in final_state["history"]:
        print(step)

    print("\n===== FINAL ANSWER =====")
    print(final_state["final_answer"])
