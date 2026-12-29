NAME = "Microsoft Agent Framework"
REPO = "microsoft/agent-framework"
PACKAGES = ["agent-framework-core", "agent-framework-openai"]


def run(url, tools, prompt, stream):
    import asyncio

    from agent_framework import Agent
    from agent_framework.openai import OpenAIChatCompletionClient

    agent = Agent(OpenAIChatCompletionClient(model="fake-model", api_key="none", base_url=url), tools=tools)

    async def go():
        if not stream:
            return (await agent.run(prompt)).text
        answer = ""
        async for update in agent.run(prompt, stream=True):
            answer += update.text or ""
        return answer
    return asyncio.run(go())
