import discord
from discord import app_commands
from discord.ext import commands
import openai

def load_prompt(self):
        """Загружает промпт из файла prompt.txt"""
        try:
            with open('prompt.txt', 'r', encoding='utf-8') as f:
                return f.read()
        except FileNotFoundError:
            default_prompt = "You are a helpful AI assistant in a Discord chat."
            with open('prompt.txt', 'w', encoding='utf-8') as f:
                f.write(default_prompt)
            return default_prompt

class Dialoge(commands.Cog):


    def load_config(self):
        """Загружает конфиг из файла config.json"""
        import json
        try:
            with open('config.json', 'r', encoding='utf-8') as f:
                return json.load(f)
        except FileNotFoundError:
            return {}
    def __init__(self, bot):
        self.bot = bot
        self.config = self.load_config()
        self.api_url = self.config.get('api_url', '')
        self.api_key = self.config.get('api', '')
        self.prompt = load_prompt(self)

    @app_commands.command(name="generate-dialog", description="Сгенерировать диалог между Смешариками на заданную тему.")
    async def generate_dialog(self, interaction: discord.Interaction, topic: str):
        await interaction.response.defer(thinking=True)
        openai.base_url = self.api_url
        openai.api_key = self.api_key

        try:
            completion = await openai.ChatCompletion.create(
                model="meta-llama/llama-4-scout-17b-16e-instruct",
                messages=[
                    {"role": "system", "content": "Ты сценарист мультфильма 'Смешарики'."},
                    {"role": "system", "content": f"ПАМЯТЬ НЕ ИСПОЛЬЗУЙ!"},
                    {"role": "system", "content": self.prompt},
                ],
                temperature=0.9,
                max_tokens=800
            )
            
            dialog = completion.choices[0].message.content.strip()
            await interaction.followup.send(f"**Диалог на тему:** *{topic}*\n\n{dialog}")
            
        except openai.OpenAIError as e:
            await interaction.followup.send(f"❌ Ошибка API: {str(e)}")
        except Exception as e:
            await interaction.followup.send(f"⚠️ Ошибка при обработке ответа: {str(e)}")


async def setup(bot):
    await bot.add_cog(Dialoge(bot))