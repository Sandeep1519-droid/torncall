NAME = "smolagents"
REPO = "huggingface/smolagents"
PACKAGES = ["smolagents[openai]"]
FINISH_TOOL = "final_answer"


def run(url, tools, prompt, stream):
    from smolagents import OpenAIModel, ToolCallingAgent, tool

    agent = ToolCallingAgent(tools=[tool(t) for t in tools], stream_outputs=stream, verbosity_level=-1,
                             model=OpenAIModel("fake-model", api_base=url, api_key="none"))
    return str(agent.run(prompt))
