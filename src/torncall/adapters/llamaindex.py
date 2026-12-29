NAME = "LlamaIndex"
REPO = "run-llama/llama_index"
PACKAGES = ["llama-index-core", "llama-index-llms-openai", "llama-index-llms-openai-like"]


def run(url, tools, prompt, stream):
    import asyncio

    from llama_index.core.agent.workflow import FunctionAgent
    from llama_index.llms.openai_like import OpenAILike

    llm = OpenAILike(model="fake-model", api_base=url, api_key="none",
                     is_chat_model=True, is_function_calling_model=True)

    async def go():
        return str(await FunctionAgent(tools=tools, llm=llm, streaming=stream).run(prompt))
    return asyncio.run(go())
