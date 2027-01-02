"""RAG agentique avec LangChain (`create_agent`) : le LLM choisit les outils de
recherche, interroge l'index, gère son contexte puis génère la réponse sourcée."""
from __future__ import annotations

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ..models import get_chat_llm
from ..rag.pipeline import RAGAnswer, RAGPipeline, cited_indices, load_prompt
from ..rag.retriever import MultimodalRetriever
from .tools import SourceCollector, build_tools

MAX_HISTORY_TURNS = 4   # gestion du contexte conversationnel
RECURSION_LIMIT = 12    # borne la boucle raisonnement/outils


class MaintiDocAgent:
    def __init__(self, retriever: MultimodalRetriever | None = None, llm=None,
                 prompt_name: str = "agent_v1"):
        self.retriever = retriever or MultimodalRetriever()
        self.llm = llm or get_chat_llm()
        self.prompt = load_prompt(prompt_name)

    def run(self, question: str, history: list[tuple[str, str]] | None = None,
            doc_id: str | None = None) -> RAGAnswer:
        collector = SourceCollector()
        agent = create_agent(self.llm, build_tools(self.retriever, collector, doc_id),
                             system_prompt=self.prompt["system"])

        messages = []
        for user_msg, bot_msg in (history or [])[-MAX_HISTORY_TURNS:]:
            messages += [HumanMessage(user_msg), AIMessage(bot_msg)]
        messages.append(HumanMessage(question))

        result = agent.invoke({"messages": messages}, config={"recursion_limit": RECURSION_LIMIT})
        out_msgs = result["messages"][len(messages):]
        answer = out_msgs[-1].content if out_msgs else ""

        trace: dict[str, dict] = {}
        for m in out_msgs:
            if isinstance(m, AIMessage):
                for tc in m.tool_calls or []:
                    trace[tc["id"]] = {"tool": tc["name"], "args": tc["args"]}
            elif isinstance(m, ToolMessage) and m.tool_call_id in trace:
                trace[m.tool_call_id]["preview"] = str(m.content)[:200]

        cited = cited_indices(answer, len(collector.hits))
        if not cited:
            # Petit modèle (ex. qwen2.5:3b) : il saute parfois les outils. On repasse par
            # le RAG classique, qui interroge toujours l'index avant de répondre.
            repli = RAGPipeline(retriever=self.retriever, llm=self.llm).answer(question, doc_id=doc_id)
            if repli.cited:
                repli.trace = list(trace.values()) + [{"tool": "repli_rag_classique", "args": {"query": question}}]
                return repli
        return RAGAnswer(answer=answer, sources=collector.hits, cited=cited,
                         prompt_version=self.prompt["version"], trace=list(trace.values()))
