"""Conversation preparation, card tools, and result delivery."""

from contextlib import nullcontext

import logging

from ..adapters import sources
from ..adapters.ai import agent, general, tasks
from ..adapters.ai.context import Context
from ..persistence import chat as store, agent_sessions, database as db
from ..domain.contracts import ApplicationError
from ..observability import event

log = logging.getLogger(__name__)
READ_CARD = {
    "type": "function",
    "function": {
        "name": "read_card",
        "description": "Read selected fields of a referenced information card from stored data. Text is paginated; use next_offset for another excerpt.",
        "parameters": {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "fields": {
                    "type": "array",
                    "items": {
                        "type": "string",
                        "enum": ["metadata", "summary", "text"],
                    },
                },
                "offset": {"type": "integer", "minimum": 0},
                "length": {"type": "integer", "minimum": 1, "maximum": 8000},
            },
            "required": ["id"],
        },
    },
}


def configuration():
    context = tasks.context()
    context = {**context, **context["modules"]["summary"]}
    if context["mode"] != "general":
        raise ValueError("Enable the general model to use conversations")
    if not context["base"] or not context["model"]:
        raise ValueError("Configure LLM_BASE_URL and LLM_MODEL for conversations")
    Context(context["tasks"]["chat"], context["model"])
    return context


def status():
    try:
        configuration()
        return {"enabled": True}
    except ValueError as exc:
        return {"enabled": False, "detail": str(exc)}


def create():
    try:
        return store.create(configuration())
    except ValueError as exc:
        raise ApplicationError(503, str(exc)) from exc


def submit(id, request_id, text, references):
    try:
        context = configuration()
    except ValueError as exc:
        raise ApplicationError(503, str(exc)) from exc

    def prepare(row, c):
        history = agent.History.restore(row["history"], retained=True)
        for previous in reversed(history.messages):
            if previous.get("_request_id"):
                previous["_outcome"] = row["history"].get("status", "complete")
                if previous["_outcome"] != "complete":
                    previous["_partial"] = row.get("progress") or {}
                break
        history.recover(None)
        messages = history.messages
        instruction = {
            "role": "system",
            "content": context["tasks"]["chat"]["prompt"]
            + "\n"
            + context["tasks"]["chat"].get("skill", ""),
        }
        if messages and messages[0]["role"] == "system":
            messages[0] = instruction
        else:
            messages.insert(0, instruction)
        messages.append(
            {
                "role": "user",
                "content": text,
                "_request_id": str(request_id),
                "_refs": store.references(c, references),
            }
        )
        return {
            "messages": messages,
            "summary": history.summary,
            "covered": history.covered,
            "status": "pending",
        }

    return store.submit(id, request_id, context, prepare)


def run_once(client=None, shutdown=None):
    session = store.claim()
    if session is None:
        return False
    state = session["history"]
    if state.get("status") == "pending":
        state["status"] = "running"
    history = agent.History.restore(
        state,
        retained=True,
        checkpoint=lambda state: agent_sessions.save(session, state),
    )

    def check():
        if shutdown is not None and shutdown.is_set():
            raise agent.Interrupted("Worker is stopping")
        with db.connect() as c:
            try:
                agent_sessions.owned(c, session)
            except agent_sessions.SessionBusy as exc:
                raise agent.Cancelled(
                    "Conversation was stopped or ownership changed"
                ) from exc

    try:
        context = session["context"]
        with nullcontext(client) if client is not None else sources.client() as client:
            general.activate(
                client,
                context,
                [],
                task="chat",
                kinds=session["kinds"],
                history=history,
                deadline=session["deadline"].timestamp() if session["deadline"] else None,
                activation_id=session["activation"],
                session_id=session["id"],
                local_tools=[(READ_CARD, lambda args: store.read_card(session, args))],
                progress=lambda value: store.progress(session, value),
                check_active=check,
                context_manager=Context(context["tasks"]["chat"], context["model"]),
            )
        store.finish(session)
    except agent.Interrupted:
        pass
    except (agent.Cancelled, agent_sessions.SessionBusy):
        pass
    except Exception as exc:
        error = (
            str(exc)
            if isinstance(exc, ValueError)
            else type(exc).__name__ + "; conversation failed. Try again."
        )
        try:
            store.finish(session, error)
        except agent_sessions.SessionBusy:
            pass
        event(
            log,
            "conversation_failed",
            session=str(session["id"]),
            activation=str(session["activation"]),
            error=type(exc).__name__,
        )
    return True
