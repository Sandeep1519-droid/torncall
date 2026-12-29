// NAME      OpenAI Agents SDK (JS)
// REPO      openai/openai-agents-js
// PACKAGES  @openai/agents openai zod
import { Agent, OpenAIChatCompletionsModel, run as start, setTracingDisabled, tool } from "@openai/agents";
import OpenAI from "openai";

export async function run(url, tools, prompt, stream) {
  setTracingDisabled(true);
  const agent = new Agent({
    name: "Payer",
    model: new OpenAIChatCompletionsModel(new OpenAI({ baseURL: url, apiKey: "none" }), "fake-model"),
    tools: tools.map((t) => tool({ name: t.name, description: t.description, parameters: t.schema, execute: t.run })),
  });
  if (!stream) return (await start(agent, prompt)).finalOutput;
  const result = await start(agent, prompt, { stream: true });
  for await (const _ of result);
  await result.completed;
  return result.finalOutput;
}
