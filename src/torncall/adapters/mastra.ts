// NAME      Mastra
// REPO      mastra-ai/mastra
// PACKAGES  @mastra/core zod
import { Agent } from "@mastra/core/agent";
import { createTool } from "@mastra/core/tools";

export async function run(url, tools, prompt, stream) {
  const agent = new Agent({
    id: "payer", name: "Payer", instructions: "You pay people.",
    model: { id: "fake/fake-model", url, apiKey: "none" },
    tools: Object.fromEntries(tools.map((t) => [
      t.name, createTool({ id: t.name, description: t.description, inputSchema: t.schema, execute: t.run })])),
  });
  if (!stream) return (await agent.generate(prompt)).text;
  let answer = "";
  for await (const part of (await agent.stream(prompt)).fullStream) {
    if (part.type === "error") throw part.payload.error; // Mastra reports a failed model call as a part of the stream
    if (part.type === "text-delta") answer += part.payload.text;
  }
  return answer;
}
