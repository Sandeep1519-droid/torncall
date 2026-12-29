// NAME      LangChain.js
// REPO      langchain-ai/langchainjs
// PACKAGES  langchain @langchain/openai @langchain/core zod
import { ChatOpenAI } from "@langchain/openai";
import { createAgent, tool } from "langchain";

export async function run(url, tools, prompt, stream) {
  const agent = createAgent({
    model: new ChatOpenAI({ model: "fake-model", apiKey: "none", configuration: { baseURL: url } }),
    tools: tools.map((t) => tool(t.run, { name: t.name, description: t.description, schema: t.schema })),
  });
  const question = { messages: [{ role: "user", content: prompt }] };
  if (!stream) return (await agent.invoke(question)).messages.at(-1).text;
  let answer = "";
  for await (const [message] of await agent.stream(question, { streamMode: "messages" })) {
    if (message.type === "ai") answer += message.text;
  }
  return answer;
}
