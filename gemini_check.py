from dotenv import load_dotenv
from google import genai
load_dotenv()
client = genai.Client()
print(client.interactions.create(model="gemini-3.5-flash-lite", input="Say hello in five words.").output_text)