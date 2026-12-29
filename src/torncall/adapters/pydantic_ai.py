NAME = "Pydantic AI"
REPO = "pydantic/pydantic-ai"
PACKAGES = ["pydantic-ai-slim[openai]"]


def run(url, tools, prompt, stream):
    import asyncio

    from pydantic_ai import Agent
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.providers.openai import OpenAIProvider

    model = OpenAIChatModel("fake-model", provider=OpenAIProvider(base_url=url, api_key="none"))
    agent = Agent(model, tools=tools)

    async def watch(_ctx, events):
        async for _ in events:
            pass

    async def go():
        return (await agent.run(prompt, event_stream_handler=watch if stream else None)).output
    return str(asyncio.run(go()))
