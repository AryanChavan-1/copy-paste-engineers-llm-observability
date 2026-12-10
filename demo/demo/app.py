"""Demo app: a simple LangChain chain instrumented with llm-obs-sdk.

Run:
    OPENAI_API_KEY=sk-... uv run python demo/demo/app.py

Spans flow: demo app → OTel Collector (localhost:4317) → ClickHouse → Grafana.
"""

import os
import sys

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI

from llm_obs import LlmObsCallbackHandler, configure


def build_chain(model: str = "gpt-4o-mini") -> object:
    prompt = ChatPromptTemplate.from_messages(
        [
            ("system", "You are a concise assistant. Reply in one sentence."),
            ("human", "{question}"),
        ]
    )
    llm = ChatOpenAI(model=model, temperature=0)
    return prompt | llm | StrOutputParser()


def main() -> None:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("ERROR: OPENAI_API_KEY is not set.", file=sys.stderr)
        sys.exit(1)

    otlp_endpoint = os.getenv("OTLP_ENDPOINT", "http://localhost:4317")
    service_name = os.getenv("SERVICE_NAME", "llm-obs-demo")

    tracer = configure(service_name=service_name, otlp_endpoint=otlp_endpoint)
    chain = build_chain()

    questions = [
        "What is observability in software systems?",
        "Why is cost tracking important for LLM applications?",
        "What is the difference between p50 and p99 latency?",
    ]

    print(f"Sending {len(questions)} requests via {service_name} → {otlp_endpoint}\n")

    for i, q in enumerate(questions, 1):
        handler = LlmObsCallbackHandler(
            tracer=tracer,
            route="/demo/ask",
            redact_content=False,
        )
        answer = chain.invoke({"question": q}, config={"callbacks": [handler]})
        print(f"[{i}] Q: {q}")
        print(f"     A: {answer}\n")

    print("Done — check Grafana at http://localhost:3000")


if __name__ == "__main__":
    main()
