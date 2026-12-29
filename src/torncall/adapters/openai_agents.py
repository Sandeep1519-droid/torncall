NAME = "OpenAI Agents SDK"
REPO = "openai/openai-agents-python"
PACKAGES = ["openai-agents"]


def run(url, tools, prompt, stream):
    import asyncio

    from agents import Agent, OpenAIChatCompletionsModel, Runner, function_tool, set_tracing_disabled
    from openai import AsyncOpenAI

    set_tracing_disabled(True)
    model = OpenAIChatCompletionsModel("fake-model", AsyncOpenAI(base_url=url, api_key="none"))
    agent = Agent(name="Payer", model=model, tools=[function_tool(t) for t in tools])

    async def go():
        if not stream:
            return (await Runner.run(agent, prompt)).final_output
        result = Runner.run_streamed(agent, prompt)
        async for _ in result.stream_events():
            pass
        return result.final_output
    return str(asyncio.run(go()))
