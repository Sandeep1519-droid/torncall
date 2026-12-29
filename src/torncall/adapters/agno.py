from . import RunFailed

NAME = "Agno"
REPO = "agno-agi/agno"
PACKAGES = ["agno", "openai"]


def run(url, tools, prompt, stream):
    from agno.agent import Agent, RunErrorEvent
    from agno.models.openai.like import OpenAILike

    agent = Agent(model=OpenAILike(id="fake-model", base_url=url, api_key="none"), tools=tools, telemetry=False)
    if not stream:
        result = agent.run(prompt)
        if str(getattr(result.status, "value", result.status)).lower() == "error":  # Agno returns errors
            raise RunFailed(f"Agno status=error: {result.content}")
        return str(result.content)
    answer = ""
    for event in agent.run(prompt, stream=True):
        if isinstance(event, RunErrorEvent):
            raise RunFailed(f"Agno RunErrorEvent: {event.content}")
        answer += getattr(event, "content", None) or ""
    return answer
