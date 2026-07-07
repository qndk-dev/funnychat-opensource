import discord
from discord.ext import commands
from discord import app_commands, ui

class StatusModal(ui.Modal, title="Изменить статус бота"):
    type = ui.TextInput(label="Тип статуса", placeholder="играет, слушает, смотрит, стримит")
    text = ui.TextInput(label="Текст статуса", placeholder="Что делает бот")

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer()

class StatusManager(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def has_required_role(self, interaction: discord.Interaction) -> bool:
        role_id = 1284949456374202480
        return any(role.id == role_id for role in interaction.user.roles)

    @app_commands.command(name="set-status", description="Изменить статус бота (доступно только для админов).")
    async def set_status(self, interaction: discord.Interaction):
        if not self.has_required_role(interaction):
            await interaction.response.send_message("<a:Angry:1423396986643550238> У тебя нет прав для использования этой команды.", ephemeral=True)
            return

        modal = StatusModal()
        await interaction.response.send_modal(modal)
        await modal.wait()

        activity_type_map = {
            "играет": discord.ActivityType.playing,
            "слушает": discord.ActivityType.listening,
            "смотрит": discord.ActivityType.watching,
            "стримит": discord.ActivityType.streaming
        }

        if modal.type.value.lower() not in activity_type_map:
            await interaction.followup.send(
                "❌ Неверный тип. Используй: `играет`, `слушает`, `смотрит`, `стримит`", ephemeral=True
            )
            return

        activity_type = activity_type_map[modal.type.value.lower()]

        if activity_type == discord.ActivityType.streaming:
            activity = discord.Streaming(name=modal.text.value, url="https://www.youtube.com/watch?v=PkT0PJwy8mI")  
        else:
            activity = discord.Activity(type=activity_type, name=modal.text.value)

        await self.bot.change_presence(activity=activity)
        await interaction.followup.send(f"<a:DinkDonk:1423396525484150834> Статус бота изменён: **{modal.type.value.capitalize()} {modal.text.value}**", ephemeral=True)

async def setup(bot):
    await bot.add_cog(StatusManager(bot))
