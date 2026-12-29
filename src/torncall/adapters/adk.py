from . import RunFailed

NAME = "Google ADK"
REPO = "google/adk-python"
PACKAGES = ["google-adk", "litellm"]


def run(url, tools, prompt, stream):
    import asyncio

    from google.adk.agents import LlmAgent
    from google.adk.agents.run_config import RunConfig, StreamingMode
    from google.adk.models.lite_llm import LiteLlm
    from google.adk.runners import InMemoryRunner
    from google.genai import types

    agent = LlmAgent(name="payer", model=LiteLlm(model="openai/fake-model", api_base=url, api_key="none"), tools=tools)

    async def go():
        runner = InMemoryRunner(agent, app_name="torncall")
        session = await runner.session_service.create_session(app_name="torncall", user_id="u")
        answer = ""
        async for event in runner.run_async(
                user_id="u", session_id=session.id,
                new_message=types.Content(role="user", parts=[types.Part(text=prompt)]),
                run_config=RunConfig(streaming_mode=StreamingMode.SSE if stream else StreamingMode.NONE)):
            if event.error_code:  # ADK reports a failed model call as an event
                raise RunFailed(f"ADK event error_code={event.error_code}")
            if event.content and not event.partial:
                answer += "".join(p.text or "" for p in event.content.parts or [])
        return answer
    return asyncio.run(go())
