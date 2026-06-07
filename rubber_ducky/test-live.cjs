const openaiKey = process.env.OPENAI_API_KEY;
const geminiKey = process.env.GEMINI_API_KEY;

async function testOpenAI() {
  if (!openaiKey) return;
  console.log("Testing OpenAI Live Mode (gpt-5.4-nano)...");
  try {
    const res = await fetch("https://api.openai.com/v1/chat/completions", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Authorization": `Bearer ${openaiKey}`
      },
      body: JSON.stringify({
        model: "gpt-5.4-nano",
        messages: [
          { role: "system", content: "You are a senior software engineer AI assistant. Respond in 1 short sentence." },
          { role: "user", content: "Say hello!" }
        ],
        max_completion_tokens: 50
      })
    });
    
    const status = res.status;
    const text = await res.text();
    console.log(`OpenAI Status: ${status}`);
    if (status === 200) {
      console.log(`OpenAI Response: ${text.substring(0, 300)}`);
    } else {
      console.log(`OpenAI Error Response: ${text.substring(0, 300)}`);
    }
  } catch (error) {
    console.error("❌ OpenAI Test Failed:", error);
  }
}

async function testGemini() {
  if (!geminiKey) return;
  console.log("\nTesting Gemini Live Mode (gemini-3.1-flash-lite)...");
  try {
    const url = `https://generativelanguage.googleapis.com/v1beta/models/gemini-3.1-flash-lite:generateContent?key=${geminiKey}`;
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        systemInstruction: { parts: [{ text: "You are a senior software engineer AI assistant. Respond in 1 short sentence." }] },
        contents: [{ parts: [{ text: "Say hello!" }] }],
        generationConfig: { maxOutputTokens: 50 }
      })
    });
    
    const status = res.status;
    const text = await res.text();
    console.log(`Gemini Status: ${status}`);
    if (status === 200) {
      console.log(`Gemini Response: ${text.substring(0, 300)}`);
    } else {
      console.log(`Gemini Response: ${text.substring(0, 300)}`);
    }
  } catch (error) {
    console.error("❌ Gemini Test Failed:", error);
  }
}

async function run() {
  await testOpenAI();
  await testGemini();
}

run();
