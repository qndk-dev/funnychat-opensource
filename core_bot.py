import discord
from discord.ext import commands
import json
import logging
import os
import sys
import asyncio
import argparse
import dotenv

# Парсим аргументы командной строки
parser = argparse.ArgumentParser(description='FunnyChat Discord Bot')
parser.add_argument('--debug', action='store_true', help='Enable debug logging')
args = parser.parse_args()

dotenv.load_dotenv()


# Добавляем папку с когами в путь
sys.path.append(os.path.join(os.path.dirname(__file__), 'cogs'))

# Логирование
log_level = logging.DEBUG if args.debug else logging.INFO
logging.basicConfig(
    level=log_level,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

logger.info("="*50)
logger.info("FunnyChat Bot Starting...")
logger.info(f"Debug mode: {args.debug}")
logger.info("="*50)

# Загружаем конфиг
try:
    with open('config.json', 'r', encoding='utf-8') as f:
        config = json.load(f)
    logger.info("✓ Config loaded successfully")
except FileNotFoundError:
    logger.error("✗ config.json not found!")
    sys.exit(1)
except json.JSONDecodeError as e:
    logger.error(f"✗ Invalid JSON in config.json: {e}")
    sys.exit(1)

TOKEN = config.get('token', '')
if not TOKEN:
    logger.error("✗ No token found in config.json")
    sys.exit(1)

logger.info(f"✓ Token loaded (length: {len(TOKEN)})")

# Разрешённые пользователи для админ-команд
OWNERS = {1107286778492231740, 1010120634187137034}

# Эмодзи по умолчанию
EMOJIS = {
    "success": "<a:PeepoClap2x:1496921518729461952>",
    "error": "<a:Aware2x:1496923096039292999>",
    "reload": "<a:DinkDonk1x:1496923935072321767>",
    "sync": "<a:Nod2x:1496924093243723786>",
    "denied": "<a:Angry1x:1496924448354336843>"
}

# Интенты
intents = discord.Intents.default()
intents.message_content = True
intents.guilds = True
intents.messages = True
intents.members = True

logger.info("✓ Intents configured")

# ==========================
# МОДАЛ ДЛЯ СОЗДАНИЯ АЛИАСА
# ==========================
class AliasModal(discord.ui.Modal, title='Создание алиаса команды'):
    command_name = discord.ui.TextInput(
        label='Полное имя команды',
        placeholder='Например: clear-history',
        required=True,
        max_length=50
    )
    
    alias_name = discord.ui.TextInput(
        label='Короткий алиас',
        placeholder='Например: ch',
        required=True,
        max_length=20
    )

    def __init__(self, user_id):
        super().__init__()
        self.user_id = user_id

    async def on_submit(self, interaction: discord.Interaction):
        # Загружаем алиасы пользователя
        aliases_file = 'user_aliases.json'
        if os.path.exists(aliases_file):
            with open(aliases_file, 'r', encoding='utf-8') as f:
                all_aliases = json.load(f)
        else:
            all_aliases = {}

        user_id_str = str(self.user_id)
        if user_id_str not in all_aliases:
            all_aliases[user_id_str] = {}

        # Сохраняем алиас
        command = self.command_name.value.strip().replace('-', '_')
        alias = self.alias_name.value.strip()
        
        all_aliases[user_id_str][alias] = command

        # Сохраняем в файл
        with open(aliases_file, 'w', encoding='utf-8') as f:
            json.dump(all_aliases, f, indent=4, ensure_ascii=False)

        await interaction.response.send_message(
            f"{EMOJIS['success']} Алиас создан! Теперь `!{alias}` → `!{command}`",
            ephemeral=True
        )
        logger.info(f"Alias created by {interaction.user}: !{alias} -> !{command}")

# ==========================
# ФЕЙКОВОЕ ВЗАИМОДЕЙСТВИЕ
# ==========================
class FakeInteraction:
    """Фейковое взаимодействие для конвертации слэш-команд"""
    def __init__(self, ctx):
        self.user = ctx.author
        self.guild = ctx.guild
        self.channel = ctx.channel
        self.message = ctx.message
        self._ctx = ctx
        self._responded = False

    async def response_send_message(self, content=None, *, embed=None, ephemeral=False, **kwargs):
        """Имитация interaction.response.send_message"""
        self._responded = True
        if ephemeral:
            try:
                await self.user.send(content=content, embed=embed, **kwargs)
            except:
                msg = await self._ctx.send(f"{self.user.mention} {content or ''}", embed=embed, **kwargs)
                await asyncio.sleep(10)
                try:
                    await msg.delete()
                except:
                    pass
        else:
            await self._ctx.send(content=content, embed=embed, **kwargs)

    @property
    def response(self):
        """Возвращает объект с методом send_message"""
        class Response:
            def __init__(self, parent):
                self.parent = parent
            
            async def send_message(self, content=None, *, embed=None, ephemeral=False, **kwargs):
                await self.parent.response_send_message(content, embed=embed, ephemeral=ephemeral, **kwargs)
        
        return Response(self)

# ==========================
# БОТ С КОНВЕРТАЦИЕЙ КОМАНД
# ==========================
class MyBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix='!', intents=intents, case_insensitive=True)
        self.config = config
        self.logger = logger

    async def setup_hook(self):
        logger.info("Running setup_hook...")
        
        # Загружаем все коги при старте
        cogs_dir = './cogs'
        if not os.path.exists(cogs_dir):
            logger.warning(f"Cogs directory '{cogs_dir}' not found, creating it...")
            os.makedirs(cogs_dir)
        
        cog_files = [f for f in os.listdir(cogs_dir) if f.endswith('.py') and not f.startswith('_')]
        logger.info(f"Found {len(cog_files)} cog files: {cog_files}")
        
        for filename in cog_files:
            try:
                await self.load_extension(f'cogs.{filename[:-3]}')
                logger.info(f'✓ Loaded cog: {filename[:-3]}')
            except Exception as e:
                logger.error(f'✗ Failed to load cog {filename[:-3]}: {e}', exc_info=args.debug)

        # Синхронизируем слэш-команды
        logger.info("Syncing slash commands...")
        try:
            synced = await self.tree.sync()
            logger.info(f'✓ Synced {len(synced)} slash commands')
        except Exception as e:
            logger.error(f'✗ Failed to sync slash commands: {e}', exc_info=args.debug)
        
        # Конвертируем все слэш-команды в префиксные
        await self._convert_slash_to_prefix()

    async def _convert_slash_to_prefix(self):
        """Конвертирует все слэш-команды в префиксные команды"""
        logger.info("Converting slash commands to prefix commands...")
        converted = 0
        
        for command in self.tree.get_commands():
            # Преобразуем имя команды (slash-command -> slash_command)
            command_name = command.name.replace('-', '_')
            
            # Пропускаем, если команда уже существует
            if self.get_command(command_name):
                logger.debug(f"Skipping {command_name} - already exists as prefix command")
                continue

            # Создаём wrapper для слэш-команды
            async def create_prefix_command(cmd_obj):
                @commands.command(name=cmd_obj.name.replace('-', '_'))
                async def wrapper(ctx, *args):
                    # Создаём фейковое взаимодействие
                    fake_interaction = FakeInteraction(ctx)
                    
                    # Парсим аргументы для слэш-команды
                    params = {}
                    for i, param in enumerate(cmd_obj.parameters):
                        if i < len(args):
                            # Конвертируем типы если нужно
                            if param.type == discord.AppCommandOptionType.integer:
                                try:
                                    params[param.name] = int(args[i])
                                except ValueError:
                                    await ctx.send(f"{EMOJIS['error']} Параметр `{param.name}` должен быть числом!")
                                    return
                            elif param.type == discord.AppCommandOptionType.user:
                                # Пробуем найти пользователя
                                try:
                                    user_id = int(args[i].strip('<@!>'))
                                    params[param.name] = ctx.guild.get_member(user_id)
                                except:
                                    await ctx.send(f"{EMOJIS['error']} Не могу найти пользователя!")
                                    return
                            else:
                                params[param.name] = args[i]
                        elif param.required:
                            await ctx.send(f"{EMOJIS['error']} Не хватает параметра: `{param.name}`")
                            return
                    
                    # Вызываем оригинальную слэш-команду
                    try:
                        # Получаем binding (cog instance) если команда из кога
                        if hasattr(cmd_obj, 'binding') and cmd_obj.binding:
                            await cmd_obj.callback(cmd_obj.binding, fake_interaction, **params)
                        else:
                            await cmd_obj.callback(fake_interaction, **params)
                    except Exception as e:
                        await ctx.send(f"{EMOJIS['error']} Ошибка: {e}")
                        logger.error(f"Error in converted command {cmd_obj.name}: {e}", exc_info=True)
                
                wrapper.help = cmd_obj.description
                return wrapper

            prefix_cmd = await create_prefix_command(command)
            self.add_command(prefix_cmd)
            converted += 1
            logger.debug(f"Converted /{command.name} -> !{command_name}")
        
        logger.info(f"✓ Converted {converted} slash commands to prefix commands")

    async def get_context(self, message, *, cls=commands.Context):
        """Переопределяем получение контекста для поддержки алиасов"""
        ctx = await super().get_context(message, cls=cls)
        
        # Если команда не найдена, проверяем алиасы пользователя
        if ctx.command is None and ctx.prefix:
            # Получаем потенциальное имя команды
            content_without_prefix = message.content[len(ctx.prefix):]
            potential_alias = content_without_prefix.split()[0] if content_without_prefix else None
            
            if potential_alias:
                # Загружаем алиасы пользователя
                aliases_file = 'user_aliases.json'
                if os.path.exists(aliases_file):
                    with open(aliases_file, 'r', encoding='utf-8') as f:
                        all_aliases = json.load(f)
                    
                    user_id_str = str(message.author.id)
                    if user_id_str in all_aliases and potential_alias in all_aliases[user_id_str]:
                        # Заменяем алиас на реальную команду
                        real_command = all_aliases[user_id_str][potential_alias]
                        new_content = message.content.replace(
                            f"{ctx.prefix}{potential_alias}",
                            f"{ctx.prefix}{real_command}",
                            1
                        )
                        
                        # Создаём новое сообщение с заменённой командой
                        message.content = new_content
                        ctx = await super().get_context(message, cls=cls)
                        
                        if ctx.command:
                            logger.info(f"Alias resolved: !{potential_alias} -> !{real_command} for user {message.author}")
        
        return ctx

    async def on_ready(self):
        logger.info("="*50)
        logger.info(f'✓ {self.user} успешно вошёл в Discord!')
        logger.info(f'✓ Bot ID: {self.user.id}')
        logger.info(f'✓ Guilds: {len(self.guilds)}')
        logger.info(f'✓ Prefix commands: {len(self.commands)}')
        logger.info(f'✓ Slash commands: {len(self.tree.get_commands())}')
        logger.info("="*50)

    async def on_command_error(self, ctx, error):
        """Обработка ошибок команд"""
        if isinstance(error, commands.CommandNotFound):
            logger.debug(f"Command not found: {ctx.message.content}")
            return
        elif isinstance(error, commands.MissingRequiredArgument):
            await ctx.send(f"{EMOJIS['error']} Не хватает аргумента: `{error.param.name}`")
        elif isinstance(error, commands.CheckFailure):
            await ctx.send(f"{EMOJIS['denied']} У тебя нет прав для этой команды!")
        else:
            logger.error(f"Command error in {ctx.command}: {error}", exc_info=args.debug)
            await ctx.send(f"{EMOJIS['error']} Произошла ошибка: {error}")

    async def close(self):
        logger.info("Shutting down bot...")
        await super().close()


logger.info("Creating bot instance...")
bot = MyBot()

# ==========================
# ПРОВЕРКА НА ВЛАДЕЛЬЦА
# ==========================
def is_owner(interaction: discord.Interaction) -> bool:
    return interaction.user.id in OWNERS

def is_owner_check():
    async def predicate(ctx):
        return ctx.author.id in OWNERS
    return commands.check(predicate)

# ==========================
# КОМАНДЫ ДЛЯ АЛИАСОВ
# ==========================

@bot.tree.command(name="alias-create", description="Создать личный алиас для команды")
async def alias_create_slash(interaction: discord.Interaction):
    modal = AliasModal(interaction.user.id)
    await interaction.response.send_modal(modal)

@bot.command(name="alias_create", aliases=["alias", "создать_алиас"])
async def alias_create_prefix(ctx):
    """Создать личный алиас для команды"""
    class ModalButton(discord.ui.View):
        def __init__(self):
            super().__init__(timeout=60)
        
        @discord.ui.button(label="Создать алиас", style=discord.ButtonStyle.green, emoji="✏️")
        async def open_modal(self, interaction: discord.Interaction, button: discord.ui.Button):
            if interaction.user.id != ctx.author.id:
                await interaction.response.send_message(
                    f"{EMOJIS['denied']} Эта кнопка не для тебя!", 
                    ephemeral=True
                )
                return
            
            modal = AliasModal(ctx.author.id)
            await interaction.response.send_modal(modal)
            self.stop()

    view = ModalButton()
    await ctx.send("Нажми на кнопку, чтобы создать свой алиас:", view=view)

@bot.tree.command(name="alias-list", description="Показать твои алиасы")
async def alias_list_slash(interaction: discord.Interaction):
    aliases_file = 'user_aliases.json'
    if not os.path.exists(aliases_file):
        await interaction.response.send_message(
            f"{EMOJIS['error']} У тебя пока нет алиасов!",
            ephemeral=True
        )
        return

    with open(aliases_file, 'r', encoding='utf-8') as f:
        all_aliases = json.load(f)

    user_id_str = str(interaction.user.id)
    if user_id_str not in all_aliases or not all_aliases[user_id_str]:
        await interaction.response.send_message(
            f"{EMOJIS['error']} У тебя пока нет алиасов!",
            ephemeral=True
        )
        return

    embed = discord.Embed(
        title="🔖 Твои алиасы команд",
        color=discord.Color.blue()
    )
    
    for alias, command in all_aliases[user_id_str].items():
        embed.add_field(
            name=f"!{alias}",
            value=f"→ !{command}",
            inline=True
        )

    await interaction.response.send_message(embed=embed, ephemeral=True)

@bot.command(name="alias_list", aliases=["aliases", "мои_алиасы"])
async def alias_list_prefix(ctx):
    """Показать твои алиасы"""
    aliases_file = 'user_aliases.json'
    if not os.path.exists(aliases_file):
        await ctx.send(f"{EMOJIS['error']} У тебя пока нет алиасов!")
        return

    with open(aliases_file, 'r', encoding='utf-8') as f:
        all_aliases = json.load(f)

    user_id_str = str(ctx.author.id)
    if user_id_str not in all_aliases or not all_aliases[user_id_str]:
        await ctx.send(f"{EMOJIS['error']} У тебя пока нет алиасов!")
        return

    embed = discord.Embed(
        title="🔖 Твои алиасы команд",
        color=discord.Color.blue()
    )
    
    for alias, command in all_aliases[user_id_str].items():
        embed.add_field(
            name=f"!{alias}",
            value=f"→ !{command}",
            inline=True
        )

    await ctx.send(embed=embed)

@bot.tree.command(name="alias-delete", description="Удалить алиас")
async def alias_delete_slash(interaction: discord.Interaction, alias: str):
    aliases_file = 'user_aliases.json'
    if not os.path.exists(aliases_file):
        await interaction.response.send_message(
            f"{EMOJIS['error']} У тебя нет алиасов!",
            ephemeral=True
        )
        return

    with open(aliases_file, 'r', encoding='utf-8') as f:
        all_aliases = json.load(f)

    user_id_str = str(interaction.user.id)
    if user_id_str not in all_aliases or alias not in all_aliases[user_id_str]:
        await interaction.response.send_message(
            f"{EMOJIS['error']} Алиас `!{alias}` не найден!",
            ephemeral=True
        )
        return

    del all_aliases[user_id_str][alias]

    with open(aliases_file, 'w', encoding='utf-8') as f:
        json.dump(all_aliases, f, indent=4, ensure_ascii=False)

    await interaction.response.send_message(
        f"{EMOJIS['success']} Алиас `!{alias}` удалён!",
        ephemeral=True
    )

@bot.command(name="alias_delete", aliases=["alias_remove", "удалить_алиас"])
async def alias_delete_prefix(ctx, alias: str):
    """Удалить алиас"""
    aliases_file = 'user_aliases.json'
    if not os.path.exists(aliases_file):
        await ctx.send(f"{EMOJIS['error']} У тебя нет алиасов!")
        return

    with open(aliases_file, 'r', encoding='utf-8') as f:
        all_aliases = json.load(f)

    user_id_str = str(ctx.author.id)
    if user_id_str not in all_aliases or alias not in all_aliases[user_id_str]:
        await ctx.send(f"{EMOJIS['error']} Алиас `!{alias}` не найден!")
        return

    del all_aliases[user_id_str][alias]

    with open(aliases_file, 'w', encoding='utf-8') as f:
        json.dump(all_aliases, f, indent=4, ensure_ascii=False)

    await ctx.send(f"{EMOJIS['success']} Алиас `!{alias}` удалён!")

# ==========================
# СЛЭШ-КОМАНДЫ ДЛЯ УПРАВЛЕНИЯ КОГАМИ
# ==========================

@bot.tree.command(name="cog-load", description="Загрузить ког")
async def load(interaction: discord.Interaction, extension: str):
    if not is_owner(interaction):
        return await interaction.response.send_message(f"{EMOJIS['denied']} У тебя нет прав для этой команды.", ephemeral=True)
    try:
        await bot.load_extension(f"cogs.{extension}")
        await interaction.response.send_message(f"{EMOJIS['success']} Ког `{extension}` загружен!")
        logger.info(f"Loaded cog via command: {extension}")
    except Exception as e:
        await interaction.response.send_message(f"{EMOJIS['error']} Ошибка загрузки `{extension}`: {e}")

@bot.tree.command(name="cog-unload", description="Выгрузить ког")
async def unload(interaction: discord.Interaction, extension: str):
    if not is_owner(interaction):
        return await interaction.response.send_message(f"{EMOJIS['denied']} У тебя нет прав для этой команды.", ephemeral=True)
    try:
        await bot.unload_extension(f"cogs.{extension}")
        await interaction.response.send_message(f"{EMOJIS['success']} Ког `{extension}` выгружен!")
        logger.info(f"Unloaded cog via command: {extension}")
    except Exception as e:
        await interaction.response.send_message(f"{EMOJIS['error']} Ошибка выгрузки `{extension}`: {e}")

@bot.tree.command(name="cog-reload", description="Перезагрузить ког")
async def reload(interaction: discord.Interaction, extension: str):
    if not is_owner(interaction):
        return await interaction.response.send_message(f"{EMOJIS['denied']} У тебя нет прав для этой команды.", ephemeral=True)
    try:
        await bot.reload_extension(f"cogs.{extension}")
        await interaction.response.send_message(f"{EMOJIS['reload']} Ког `{extension}` перезагружен!")
        logger.info(f"Reloaded cog via command: {extension}")
    except Exception as e:
        await interaction.response.send_message(f"{EMOJIS['error']} Ошибка перезагрузки `{extension}`: {e}")

@bot.tree.command(name="core-sync", description="Синхронизировать слэш-команды")
async def sync(interaction: discord.Interaction):
    if not is_owner(interaction):
        return await interaction.response.send_message(f"{EMOJIS['denied']} У тебя нет прав для этой команды.", ephemeral=True)
    try:
        await bot.tree.sync()
        await interaction.response.send_message(f"{EMOJIS['sync']} Слэш-команды синхронизированы!")
        logger.info("Slash commands synced")
    except Exception as e:
        await interaction.response.send_message(f"{EMOJIS['error']} Ошибка синхронизации: {e}")

@bot.tree.command(name="core-restart", description="Перезапустить бота")
async def restart(interaction: discord.Interaction):
    if not is_owner(interaction):
        return await interaction.response.send_message(f"{EMOJIS['denied']} У тебя нет прав для этой команды.", ephemeral=True)
    
    await interaction.response.send_message(f"{EMOJIS['reload']} Перезапускаю бота...")
    logger.info(f"Bot restart initiated by {interaction.user}")
    
    await bot.close()
    os.execv(sys.executable, [sys.executable] + sys.argv)

@bot.tree.command(name="cog-list", description="Показать все коги")
async def list_cogs(interaction: discord.Interaction):
    loaded = [ext.replace('cogs.', '') for ext in bot.extensions.keys()]
    available = [f[:-3] for f in os.listdir('./cogs') if f.endswith('.py') and not f.startswith('_')]
    
    embed = discord.Embed(title="<a:Notes:1431609724935082065> Список когов", color=discord.Color.blue())
    embed.add_field(name="<a:Business:1431609888978505759> Загружены", value="\n".join(loaded) or "Нет", inline=False)
    
    unloaded = list(set(available) - set(loaded))
    if unloaded:
        embed.add_field(name="<a:NOOOO1x:1431611868304375878> Не загружены", value="\n".join(unloaded), inline=False)
    
    await interaction.response.send_message(embed=embed)

# ==========================
# ЗАПУСК БОТА
# ==========================
if __name__ == "__main__":
    logger.info("="*50)
    logger.info("Starting bot.run()...")
    logger.info("="*50)
    
    try:
        bot.run(TOKEN, log_handler=None)  # log_handler=None т.к. мы уже настроили logging
    except KeyboardInterrupt:
        logger.info("Bot stopped by user (Ctrl+C)")
    except discord.LoginFailure:
        logger.error("✗ Invalid token! Check your config.json")
        sys.exit(1)
    except Exception as e:
        logger.error(f"✗ Fatal error: {e}", exc_info=True)
        sys.exit(1)