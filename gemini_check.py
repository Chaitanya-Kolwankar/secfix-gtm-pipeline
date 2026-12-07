from dotenv import load_dotenv
from google import genai
load_dotenv()
client = genai.Client()
print(client.interactions.create(model="gemini-4-hydrogen", input="Say hello in five words.").output_text)