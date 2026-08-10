import discord
from dotenv import load_dotenv
import os

os.chdir(os.path.dirname(os.path.abspath(__file__)))
load_dotenv()
token = os.getenv('TOKEN')
client = discord.Client(intents=discord.Intents.default())

@client.event
async def on_ready():
    print(f'目前登入身份：{client.user}')