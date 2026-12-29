NAME = "LangChain / LangGraph"
REPO = "langchain-ai/langchain"
PACKAGES = ["langchain", "langgraph", "langchain-openai"]


def run(url, tools, prompt, stream):
    from langchain.agents import create_agent
    from langchain_openai import ChatOpenAI

    agent = create_agent(ChatOpenAI(model="fake-model", base_url=url, api_key="none"), tools)
    question = {"messages": [{"role": "user", "content": prompt}]}
    if not stream:
        return agent.invoke(question)["messages"][-1].text
    answer = ""
    for message, _ in agent.stream(question, stream_mode="messages"):
        if type(message).__name__ == "AIMessageChunk":
            answer += message.text
    return answer
