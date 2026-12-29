// NAME      Vercel AI SDK
// REPO      vercel/ai
// PACKAGES  ai @ai-sdk/openai-compatible zod
import { createOpenAICompatible } from "@ai-sdk/openai-compatible";
import { tool, ToolLoopAgent } from "ai";

export async function run(url, tools, prompt, stream) {
  const provider = createOpenAICompatible({ name: "fake", baseURL: url, apiKey: "none" });
  const agent = new ToolLoopAgent({
    model: provider("fake-model"),
    tools: Object.fromEntries(tools.map((t) => [
      t.name, tool({ description: t.description, inputSchema: t.schema, execute: t.run })])),
  });
  if (!stream) return (await agent.generate({ prompt })).text;
  let answer = "";
  for await (const part of (await agent.stream({ prompt })).fullStream) {
    if (part.type === "error") throw part.error; // the AI SDK reports a failed model call as a part of the stream
    if (part.type === "text-delta") answer += part.text;
  }
  return answer;
}
