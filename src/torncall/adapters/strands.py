NAME = "Strands Agents"
REPO = "strands-agents/harness-sdk"
PACKAGES = ["strands-agents[openai]"]
SKIP = {"over_limit": "Its tool decorator does not accept pydantic.Field limits, so there is no limit to break."}


def run(url, tools, prompt, stream):
    from strands import Agent, tool
    from strands.models.openai import OpenAIModel

    model = OpenAIModel(client_args={"base_url": url, "api_key": "none"}, model_id="fake-model", stream=stream)
    usable = [tool(t) for t in tools if t.__name__ != "transfer_small"]  # see SKIP
    return str(Agent(model=model, tools=usable, callback_handler=None)(prompt)).strip()
