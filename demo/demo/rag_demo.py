"""RAG demo: shows retrieved_context capture with llm-obs-sdk.

Uses an in-memory vector store so no external dependencies beyond OpenAI.

Run:
    OPENAI_API_KEY=sk-... uv run python demo/demo/rag_demo.py
"""

import os
import sys

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnablePassthrough
from langchain_openai import ChatOpenAI, OpenAIEmbeddings
from langchain_core.vectorstores import InMemoryVectorStore
from langchain_core.documents import Document

from llm_obs import LlmObsCallbackHandler, configure

_DOCS = [
    Document(page_content="ClickHouse is a columnar database optimised for OLAP workloads.", metadata={"src": "docs"}),
    Document(page_content="OpenTelemetry provides vendor-neutral APIs for distributed tracing.", metadata={"src": "docs"}),
    Document(page_content="Grafana is an open-source platform for metrics visualisation.", metadata={"src": "docs"}),
    Document(page_content="LLM observability covers cost, latency, token usage, and quality.", metadata={"src": "docs"}),
]


def main() -> None:
    if not os.getenv("OPENAI_API_KEY"):
        print("ERROR: OPENAI_API_KEY is not set.", file=sys.stderr)
        sys.exit(1)

    tracer = configure(
        service_name="llm-obs-rag-demo",
        otlp_endpoint=os.getenv("OTLP_ENDPOINT", "http://localhost:4317"),
    )

    embeddings = OpenAIEmbeddings()
    store = InMemoryVectorStore.from_documents(_DOCS, embeddings)
    retriever = store.as_retriever(search_kwargs={"k": 2})

    prompt = ChatPromptTemplate.from_messages(
        [
            ("system", "Answer using only the provided context.\n\nContext:\n{context}"),
            ("human", "{question}"),
        ]
    )
    llm = ChatOpenAI(model="gpt-4o-mini", temperature=0)

    chain = (
        {"context": retriever, "question": RunnablePassthrough()}
        | prompt
        | llm
        | StrOutputParser()
    )

    handler = LlmObsCallbackHandler(tracer=tracer, route="/demo/rag")
    answer = chain.invoke("What is LLM observability?", config={"callbacks": [handler]})
    print(f"Answer: {answer}")
    print("\nDone — check Grafana at http://localhost:3000")


if __name__ == "__main__":
    main()
