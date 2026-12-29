NAME = "CrewAI"
REPO = "crewAIInc/crewAI"
PACKAGES = ["crewai"]


def run(url, tools, prompt, stream):
    import os
    os.environ.update(CREWAI_TRACING_ENABLED="false", CREWAI_DISABLE_TELEMETRY="true", OTEL_SDK_DISABLED="true")
    from crewai import LLM, Agent, Crew, Task
    from crewai.tools import tool

    # a known model name, so that CrewAI uses the model's own tool calling
    llm = LLM(model="openai/gpt-4o-mini", base_url=url, api_key="none", stream=stream)
    payer = Agent(role="Payer", goal="Pay people", backstory="You pay people.", llm=llm,
                  tools=[tool(t) for t in tools])
    task = Task(description=prompt, expected_output="A confirmation", agent=payer)
    return str(Crew(agents=[payer], tasks=[task]).kickoff())
