import json
import discord
from openai import AsyncOpenAI
from discord.ext import commands
from discord import app_commands
import aiohttp
import logging
import random
import time
import psutil
import asyncio
import os
import base64
import re
from io import BytesIO
from datetime import datetime, timedelta
from typing import Dict, Optional
import discord.ui
import platform
from ollama import ChatResponse

# Константы для приватных чатов
PRIVATE_CATEGORY_ID = 1379767560005746688
ALLOWED_ROLE_ID = 1380277013092372664

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class PrivateChatView(discord.ui.View):
    def __init__(self, owner: discord.Member, channel: discord.TextChannel):
        super().__init__(timeout=None)
        self.owner = owner
        self.channel = channel

    @discord.ui.button(label="Пригласить участника", style=discord.ButtonStyle.green, custom_id="invite_member")
    async def invite_member(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner.id:
            await interaction.response.send_message("Только владелец чата может приглашать участников!", ephemeral=True)
            return

        modal = InviteMemberModal(self.channel)
        await interaction.response.send_modal(modal)

    @discord.ui.button(label="Удалить участника", style=discord.ButtonStyle.red, custom_id="remove_member")
    async def remove_member(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner.id:
            await interaction.response.send_message("Только владелец чата может удалять участников!", ephemeral=True)
            return

        modal = RemoveMemberModal(self.channel)
        await interaction.response.send_modal(modal)

    @discord.ui.button(label="Изменить промпт", style=discord.ButtonStyle.blurple, custom_id="change_prompt")
    async def change_prompt(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner.id:
            await interaction.response.send_message("Только владелец чата может менять промпт!", ephemeral=True)
            return

        modal = ChangePromptModal(self.channel)
        await interaction.response.send_modal(modal)

    @discord.ui.button(label="Удалить чат", style=discord.ButtonStyle.red, custom_id="delete_chat")
    async def delete_chat(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner.id:
            await interaction.response.send_message("Только владелец чата может удалить его!", ephemeral=True)
            return

        await interaction.response.send_message("Вы уверены, что хотите удалить этот чат? Напишите 'да' для подтверждения.", ephemeral=True)
        
        try:
            confirm_message = await interaction.client.wait_for(
                'message',
                timeout=30.0,
                check=lambda m: m.author.id == interaction.user.id and m.channel.id == self.channel.id
            )
            
            if confirm_message.content.lower() == 'да':
                await self.channel.delete()
            else:
                await interaction.followup.send("Удаление отменено.", ephemeral=True)
        except asyncio.TimeoutError:
            await interaction.followup.send("Время ожидания истекло. Удаление отменено.", ephemeral=True)

class InviteMemberModal(discord.ui.Modal, title='Пригласить участника'):
    def __init__(self, channel: discord.TextChannel):
        super().__init__()
        self.channel = channel

    member_id = discord.ui.TextInput(
        label='ID участника',
        placeholder='Введите ID участника для приглашения...',
        required=True
    )

    async def on_submit(self, interaction: discord.Interaction):
        try:
            member = await interaction.guild.fetch_member(int(self.member_id.value))
            await self.channel.set_permissions(member, read_messages=True, send_messages=True)
            await interaction.response.send_message(f"Участник {member.mention} успешно добавлен в чат!", ephemeral=True)
        except:
            await interaction.response.send_message("Не удалось найти участника с таким ID!", ephemeral=True)

class RemoveMemberModal(discord.ui.Modal, title='Удалить участника'):
    def __init__(self, channel: discord.TextChannel):
        super().__init__()
        self.channel = channel

    member_id = discord.ui.TextInput(
        label='ID участника',
        placeholder='Введите ID участника для удаления...',
        required=True
    )

    async def on_submit(self, interaction: discord.Interaction):
        try:
            member = await interaction.guild.fetch_member(int(self.member_id.value))
            await self.channel.set_permissions(member, overwrite=None)
            await interaction.response.send_message(f"Участник {member.mention} удален из чата!", ephemeral=True)
        except:
            await interaction.response.send_message("Не удалось найти участника с таким ID!", ephemeral=True)

class ChangePromptModal(discord.ui.Modal, title='Изменить промпт'):
    def __init__(self, channel: discord.TextChannel):
        super().__init__()
        self.channel = channel

    new_prompt = discord.ui.TextInput(
        label='Новый промпт',
        style=discord.TextStyle.paragraph,
        placeholder='Введите новый промпт для AI...',
        required=True,
        max_length=2000
    )

    async def on_submit(self, interaction: discord.Interaction):
        channel_id = str(self.channel.id)
        if hasattr(interaction.client.get_cog('AiChat'), 'private_chats'):
            if channel_id in interaction.client.get_cog('AiChat').private_chats:
                interaction.client.get_cog('AiChat').private_chats[channel_id]['prompt'] = self.new_prompt.value
                await interaction.response.send_message("Промпт успешно обновлен!", ephemeral=True)
            else:
                await interaction.response.send_message("Ошибка: чат не найден в системе!", ephemeral=True)
        else:
            await interaction.response.send_message("Ошибка: система приватных чатов не инициализирована!", ephemeral=True)

class AiChat(commands.Cog):

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.logger = bot.logger if hasattr(bot, 'logger') else logger
        self.start_time = time.time()
        self.environment = os.getenv("ENV")
        
        # Загрузка конфигурации
        with open('config.json', 'r', encoding='utf-8') as f:
            self.config = json.load(f)
        
        # Загрузка промпта из файла
        self.PROMPT = self.load_prompt()
        
        # Основные параметры
        self.WEBHOOK_URL = 'https://canary.discord.com/api/webhooks/1285158785538723840/CKuFB1vOrfStdTsnf93ZqQm-PyFobtov6ATkUAVt3yW1a6PZ5sTiO4kCUVOJKDueLZnR'
        self.CHARACTERS = self.config.get('characters', {
            "Система": {
                "name": "Система",
                "avatar_url": "https://i.imgur.com/tEvXttG.png"
            }
        })
        self.CHANNEL_ID = self.config.get('channel_id', None)
        
        # Выбор провайдера
        self.current_provider = self.config.get('current_provider', 'openai')
        
        # API настройки (OpenAI/Groq)
        self.api_key = self.config.get('api', '')
        self.api_url = self.config.get('api_url', 'https://api.groq.com/openai/v1')
        
        # Инициализация нового OpenAI клиента (версия 2.x)
        self.openai_client = AsyncOpenAI(
            api_key=self.api_key,
            base_url=self.api_url
        )
        
        # Модель конфигурация (OpenAI/Groq)
        self.model_config = self.config.get('model_config', {
            "model": "meta-llama/llama-4-scout-17b-16e-instruct",
            "temperature": 1.0,
            "max_tokens": 4096,
            "top_p": 1.0
        })
        
        # Ollama конфигурация
        self.ollama_config = self.config.get('ollama_config', {
            "provider_url": "127.0.0.1:11434",
            "model": "",
            "temperature": 0.7
        })
        
        # Переменные состояния
        self.message_history = []
        self.chat_status = {}
        
        # Глобальная история
        self.global_history = self.load_global_history()
        
        # Загрузка данных пользователей
        self.load_user_data()

        # Для команды /vote-clear-history
        self.vote_in_progress = False
        self.last_vote_time = None
        self.VOTE_DURATION_SECONDS = 60
        self.VOTE_CLEAR_COOLDOWN_SECONDS = 600
        self.MIN_VOTES_TO_CLEAR = 3
        self.VOTE_EMOJI = "<a:Nod2x:1496924093243723786>"

        # Для приватных чатов
        self.private_chats: Dict[str, dict] = {}
        
        # Для предсказаний
        self.users_gets_prediction = self.load_prediction_data()
        
        # Загрузка банвордов
        self.banwords = self.load_banwords()
    
    def load_prompt(self):
        """Загружает промпт из файла prompt.txt"""
        try:
            with open('prompt.txt', 'r', encoding='utf-8') as f:
                return f.read()
        except FileNotFoundError:
            logger.warning("prompt.txt не найден, создается дефолтный")
            default_prompt = "You are a helpful AI assistant in a Discord chat."
            with open('prompt.txt', 'w', encoding='utf-8') as f:
                f.write(default_prompt)
            return default_prompt
    
    def save_prompt(self):
        """Сохраняет промпт в файл prompt.txt"""
        with open('prompt.txt', 'w', encoding='utf-8') as f:
            f.write(self.PROMPT)
    
    def load_global_history(self):
        """Загружает глобальную историю из файла"""
        try:
            with open('global_history.json', 'r', encoding='utf-8') as f:
                data = f.read().strip()
                if not data:
                    return []
                return json.loads(data)
        except (FileNotFoundError, json.JSONDecodeError):
            return []
    
    def save_global_history(self):
        """Сохраняет глобальную историю в файл"""
        with open('global_history.json', 'w', encoding='utf-8') as f:
            json.dump(self.global_history, f, ensure_ascii=False, indent=4)
    
    def load_user_data(self):
        """Загружает данные пользователей из файла"""
        try:
            with open('user_data.json', 'r', encoding='utf-8') as f:
                data = f.read().strip()
                if not data:
                    self.user_data = {}
                else:
                    self.user_data = json.loads(data)
        except (FileNotFoundError, json.JSONDecodeError):
            self.user_data = {}
        self.save_user_data()
    
    def save_user_data(self):
        """Сохраняет данные пользователей в файл"""
        with open('user_data.json', 'w', encoding='utf-8') as f:
            json.dump(self.user_data, f, ensure_ascii=False, indent=4)
    
    def load_prediction_data(self):
        """Загружает список пользователей, получивших предсказания"""
        try:
            with open('prediction_data.json', 'r', encoding='utf-8') as f:
                data = f.read().strip()
                if not data:
                    return []
                return json.loads(data)
        except (FileNotFoundError, json.JSONDecodeError):
            return []
    
    def load_banwords(self):
        """Загружает список банворд из файла"""
        try:
            with open('banwords.json', 'r', encoding='utf-8') as f:
                data = json.load(f)
                return data.get('banwords', [])

        except FileNotFoundError:
            logger.warning("banwords.json не найден")
            return []
        except json.JSONDecodeError:
            logger.warning("Ошибка при загрузке banwords.json")
            return []
    
    def filter_text(self, text):
        if not self.banwords or not text:
            return text
        
        filtered_text = text
        for word in self.banwords:
            pattern = re.compile(r'\b' + re.escape(word) + r'\b', re.IGNORECASE)
            replacement = '🍅' * (len(word) + 1)
            filtered_text = pattern.sub(replacement, filtered_text)
        
        return filtered_text
    
    def save_prediction_data(self):
        """Сохраняет список пользователей, получивших предсказания"""
        with open('prediction_data.json', 'w', encoding='utf-8') as f:
            json.dump(self.users_gets_prediction, f, ensure_ascii=False, indent=4)

    def get_user(self, user_id):
        user_id_str = str(user_id)
        if user_id_str not in self.user_data:
            self.user_data[user_id_str] = {
                "persona": None,
                "ignored": False,
                "banned": False
            }
            self.save_user_data()
        else:
            if "ignored" not in self.user_data[user_id_str]:
                self.user_data[user_id_str]["ignored"] = False
                self.save_user_data()
            if "banned" not in self.user_data[user_id_str]:
                self.user_data[user_id_str]["banned"] = False
                self.save_user_data()
        return self.user_data[user_id_str]
    
    def save_config(self):
        """Сохраняет конфигурацию в файл"""
        with open('config.json', 'w', encoding='utf-8') as f:
            json.dump(self.config, f, ensure_ascii=False, indent=4)
    
    async def encode_image_from_url(self, image_url):
        """Скачивает изображение по URL и кодирует его в base64"""
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(image_url) as response:
                    if response.status == 200:
                        image_data = await response.read()
                        base64_encoded = base64.b64encode(image_data).decode('utf-8')
                        return base64_encoded
                    else:
                        logger.error(f"Не удалось скачать изображение, статус: {response.status}")
                        return None
        except Exception as e:
            logger.error(f"Ошибка при обработке изображения: {e}")
            return None

    async def encode_image_from_attachment(self, attachment):
        """Кодирует прикрепленное изображение Discord в base64"""
        try:
            image_data = await attachment.read()
            base64_encoded = base64.b64encode(image_data).decode('utf-8')
            return base64_encoded
        except Exception as e:
            logger.error(f"Ошибка при обработке прикрепленного изображения: {e}")
            return None

    async def generate_response(self, messages, image_data=None):
        try:
            if self.current_provider == 'ollama': # для провайдера ollama
                return await self.generate_response_ollama(messages, image_data)
            else:
                return await self.generate_response_openai(messages, image_data)
        except Exception as e:
            logger.error(f"Ошибка при обращении к API: {str(e)}")
            return f"Ошибка при обращении к API: {str(e)}"

    async def generate_response_openai(self, messages, image_data=None): # для опенаи
        try:
            if image_data:
                for i in range(len(messages) - 1, -1, -1):
                    if messages[i]["role"] == "user":
                        content_list = []
                        if isinstance(messages[i]["content"], str):
                            content_list.append({"type": "text", "text": messages[i]["content"]})
                        elif isinstance(messages[i]["content"], list):
                            content_list.extend(messages[i]["content"])
                        
                        content_list.append(
                            {
                                "type": "image_url",
                                "image_url": {
                                    "url": f"data:image/jpeg;base64,{image_data}"
                                }
                            }
                        )
                        messages[i]["content"] = content_list
                        break
            
            response = await self.openai_client.chat.completions.create(
                model=self.model_config.get("model", "meta-llama/llama-4-scout-17b-16e-instruct"),
                messages=messages,
                temperature=self.model_config.get("temperature", 1.0),
                max_tokens=self.model_config.get("max_tokens", 4096),
                top_p=self.model_config.get("top_p", 1.0)
            )
            
            return response.choices[0].message.content.strip()
        except Exception as e:
            logger.error(f"Ошибка при обращении к OpenAI API: {str(e)}")
            raise

    async def generate_response_ollama(self, messages, image_data=None):
        """Генерирует ответ используя Ollama"""
        try:
            from ollama import Client
            
            # Ollama не поддерживает изображения в стандартном формате
            if image_data:
                logger.warning("Ollama не поддерживает анализ изображений, используется только текст")
            
            # Формируем сообщение для Ollama (синхронный API)
            model = self.ollama_config.get("model")
            provider_url = self.ollama_config.get("provider_url", "127.0.0.1:11434")
            temperature = self.ollama_config.get("temperature", 0.7)
            
            # Создаем Ollama клиент с правильным хостом
            client = Client(host=f'{provider_url}')
            
            # Используем синхронный chat через loop.run_in_executor для избежания блокировки
            loop = asyncio.get_event_loop()
            
            response = await loop.run_in_executor(
                None,
                lambda: client.chat(
                    model=model,
                    messages=messages,
                    options={'temperature': temperature},
                    stream=False
                )
            )
            
            if isinstance(response, dict) and 'message' in response:
                return response['message']['content'].strip()
            elif isinstance(response, ChatResponse):
                return response.message.content.strip()
            else:
                return str(response).strip()
        except Exception as e:
            logger.error(f"Ошибка при обращении к Ollama API: {str(e)}")
            raise

    async def send_webhook(self, character, message):
        """Отправляет сообщение через вебхук с указанным именем и аватаром персонажа"""
        if not self.WEBHOOK_URL:
            logger.error("Основной вебхук не настроен. Сообщение не будет отправлено.")
            return

        char_info = self.CHARACTERS.get(character, self.CHARACTERS["Система"])
        display_name = char_info.get("name", character)
        avatar_url = char_info.get("avatar_url")

        try:
            async with aiohttp.ClientSession() as session:
                webhook = discord.Webhook.from_url(self.WEBHOOK_URL, session=session)
                await webhook.send(
                    content=self.filter_text(message),
                    username=display_name,
                    avatar_url=avatar_url if avatar_url else None
                )
        except Exception as e:
            logger.error(f"Ошибка при отправке сообщения через вебхук: {e}")
            try:
                async with aiohttp.ClientSession() as session:
                    webhook = discord.Webhook.from_url(self.WEBHOOK_URL, session=session)
                    await webhook.send(
                        content=f"[Ошибка отправки] {character}: {self.filter_text(message)}",
                        username=self.CHARACTERS["Система"]["name"],
                        avatar_url=self.CHARACTERS["Система"]["avatar_url"]
                    )
            except Exception as e2:
                logger.error(f"Критическая ошибка при отправке через вебхук: {e2}")
    
    def extract_save_history(self, text):
        """Извлекает данные для сохранения из ответа AI"""
        pattern = r"\[save_history_global='([^']+)'\]"
        match = re.search(pattern, text)
        if match:
            data_to_save = match.group(1)
            cleaned_text = re.sub(pattern, '', text).strip()
            return data_to_save, cleaned_text
        return None, text
    
    @commands.Cog.listener()
    async def on_ready(self):
        """Вызывается при готовности бота"""
        logger.info(f'oipohui inc "smeshhuis" is started')
    
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):

        """Обрабатывает сообщения для AI ответов"""
        # Пропускаем сообщения от самого бота и от вебхуков
        if message.author == self.bot.user or message.webhook_id is not None:
            return

        # Пропускаем пустые сообщения
        if not message.content and not message.attachments:
            return

        udata = self.get_user(message.author.id)
        if udata.get("ignored", False):
            logger.info(f"Сообщение от игнорируемого пользователя {message.author.name} ({message.author.id}) проигнорировано: {message.content}")
            return

        if udata.get("banned", False):
            return
            
        channel_id = str(message.channel.id)
        is_private_chat = channel_id in self.private_chats
        
        if not is_private_chat and (not self.CHANNEL_ID or message.channel.id != int(self.CHANNEL_ID)):
            return
            

        if self.chat_status.get(message.channel.id, True) is False:
            return
            
        if is_private_chat:
            message_history = self.private_chats[channel_id]['message_history']
            prompt = self.private_chats[channel_id]['prompt']
            webhook_url = self.private_chats[channel_id]['webhook_url']
        else:
            message_history = self.message_history
            prompt = self.PROMPT
            webhook_url = self.WEBHOOK_URL

        logger.info(f"Сообщение получено: {message.content}")

        thinking_emoji = "🕰️"
        reaction_added = False
        try:
            await message.add_reaction(thinking_emoji)
            reaction_added = True
        except discord.Forbidden:
            logger.warning("Не удалось добавить реакцию 'думаю': нет прав.")
        except discord.NotFound:
            logger.warning("Не удалось добавить реакцию 'думаю': сообщение удалено.")
            return

        try:
            image_data = None
            if message.attachments:
                for attachment in message.attachments:
                    if attachment.content_type and attachment.content_type.startswith('image/'):
                        image_data = await self.encode_image_from_attachment(attachment)
                        break
            
            if not image_data and message.content:
                image_urls = re.findall(r'(https?://\S+\.(?:jpg|jpeg|png|gif|webp))', message.content, re.IGNORECASE)
                if image_urls:
                    image_data = await self.encode_image_from_url(image_urls[0])

            persona = udata.get("persona") or message.author.display_name
            new_message = {"role": "user", "content": f"{persona}: {message.content}"}
            
            if is_private_chat:
                self.private_chats[channel_id]['message_history'].append(new_message)
                if len(self.private_chats[channel_id]['message_history']) > 30:
                    self.private_chats[channel_id]['message_history'].pop(0)
            else:
                self.message_history.append(new_message)
                if len(self.message_history) > 30:
                    self.message_history.pop(0)
            
            # Формируем сообщения для отправки с глобальной историей
            history_text = "\n".join([f"- {item}" for item in self.global_history]) if self.global_history else "Пусто."
            
            messages_to_send = [
                {"role": "system", "content": prompt},
                {"role": "system", "content": f"! ДАННЫЕ ИСТОРИИ: {history_text}"}
            ]
            
            if is_private_chat:
                messages_to_send.extend(self.private_chats[channel_id]['message_history'])
            else:
                messages_to_send.extend(self.message_history)

            ai_message_content = await self.generate_response(messages_to_send, image_data)

            if "[snapymine_trigger]" in ai_message_content:
                ai_message_content = ai_message_content.replace("[snapymine_trigger]", "").strip()
                user_id_str = str(message.author.id)
                self.user_data[user_id_str]["banned"] = True
                self.save_user_data()
                logger.info(f"Пользователь {message.author.name} ({user_id_str}) забанен министерством цензуры")

                async with aiohttp.ClientSession() as session:
                    webhook = discord.Webhook.from_url(
                        webhook_url if is_private_chat else self.WEBHOOK_URL,
                        session=session
                    )
                    char_info = self.CHARACTERS.get("Система", {"name": "Министерство цензуры", "avatar_url": "https://bureau.kz/wp-content/uploads/2022/12/1412_roskomnadzor02-1.jpeg"})
                    await webhook.send(
                        content=f"Министерство цензуры qndk: {message.author.mention} перманентно заблокирован.",
                        username="Министерство цензуры",
                        avatar_url=char_info.get("avatar_url")
                    )
                return

            # Проверяем на сохранение в глобальную историю
            save_data, ai_message_content = self.extract_save_history(ai_message_content)
            if save_data:
                self.global_history.append(save_data)
                self.save_global_history()
                logger.info(f"Сохранено в глобальную историю: {save_data}")
            
            logger.info(f"AI ответ: {ai_message_content}")

            ai_response = {"role": "assistant", "content": ai_message_content}
            if is_private_chat:
                self.private_chats[channel_id]['message_history'].append(ai_response)
            else:
                self.message_history.append(ai_response)

            if ": " in ai_message_content:
                character, msg_content = ai_message_content.split(": ", 1)
                msg_content_filtered = self.filter_text(msg_content)
                if is_private_chat:
                    async with aiohttp.ClientSession() as session:
                        webhook = discord.Webhook.from_url(webhook_url, session=session)
                        char_info = self.CHARACTERS.get(character, self.CHARACTERS["Система"])
                        await webhook.send(content=msg_content_filtered,
                                         username=char_info.get("name", character),
                                         avatar_url=char_info.get("avatar_url"))
                else:
                    await self.send_webhook(character, msg_content_filtered)
            else:
                ai_message_filtered = self.filter_text(ai_message_content)
                if is_private_chat:
                    async with aiohttp.ClientSession() as session:
                        webhook = discord.Webhook.from_url(webhook_url, session=session)
                        char_info = self.CHARACTERS["Система"]
                        await webhook.send(content=ai_message_filtered,
                                         username=char_info["name"],
                                         avatar_url=char_info["avatar_url"])
                else:
                    await self.send_webhook('Система', ai_message_filtered)

        except Exception as e:
            error_message = f"Непредвиденная ошибка: {e}"
            logger.error(error_message)
        finally:
            if reaction_added:
                try:
                    await message.remove_reaction(thinking_emoji, self.bot.user)
                except (discord.Forbidden, discord.NotFound):
                    logger.warning("Не удалось удалить реакцию 'думаю'.")
    
    @app_commands.command(name="ignore", description="Игнорировать или перестать игнорировать пользователя")
    async def ignore_command(self, interaction: discord.Interaction):
        """Включает/выключает игнорирование сообщений пользователя для AI."""
        user_id_str = str(interaction.user.id)
        udata = self.get_user(user_id_str)
        
        current_ignore_status = udata.get("ignored", False)
        new_ignore_status = not current_ignore_status
        
        self.user_data[user_id_str]["ignored"] = new_ignore_status
        self.save_user_data()
        
        if new_ignore_status:
            await interaction.response.send_message("Ваши сообщения теперь будут игнорироваться ИИ.", ephemeral=True)
            logger.info(f"Пользователь {interaction.user.name} ({user_id_str}) теперь игнорируется.")
        else:
            await interaction.response.send_message("Ваши сообщения больше не будут игнорироваться ИИ.", ephemeral=True)
            logger.info(f"Пользователь {interaction.user.name} ({user_id_str}) больше не игнорируется.")

    @app_commands.command(name="off", description="Выключает чат")
    @app_commands.checks.has_permissions(administrator=True)
    async def off_command(self, interaction: discord.Interaction):
        """Выключает чат в текущем канале"""
        self.chat_status[interaction.channel.id] = False
        await self.bot.change_presence(status=discord.Status.dnd, activity=None)
        await interaction.response.send_message("Чат отключен")

    @app_commands.command(name="on", description="Включает чат")
    @app_commands.checks.has_permissions(administrator=True)
    async def on_command(self, interaction: discord.Interaction):
        """Включает чат в текущем канале"""
        self.chat_status[interaction.channel.id] = True
        await self.bot.change_presence(status=discord.Status.online)
        await interaction.response.send_message("Чат включен")

    @app_commands.command(name="clear-history", description="Очищает историю сообщений")
    @app_commands.checks.has_permissions(administrator=True)
    async def clear_history_command(self, interaction: discord.Interaction):
        """Очищает историю сообщений AI чата"""
        self.message_history.clear()

        embed = discord.Embed(
            title="<a:VanishMe2x:1496924683679830166> История очищена",
            description="История сообщений Смешчата успешно очищена",
            color=discord.Color.yellow()
        )
        embed.set_footer(text=f"Выполнено {interaction.user.display_name}", icon_url=interaction.user.display_avatar.url)
    
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="delete-messages", description="Удаляет сообщения из истории")
    @app_commands.checks.has_permissions(administrator=True)
    async def delete_messages_command(self, interaction: discord.Interaction, count: int = 1):
        """Удаляет указанное количество сообщений из истории"""
        if count <= 0:
            await interaction.response.send_message("Количество должно быть положительным числом", ephemeral=True)
            return

        actual_deleted_count = 0
        if count > len(self.message_history):
            actual_deleted_count = len(self.message_history)
            self.message_history.clear()
        else:
            actual_deleted_count = count
            for _ in range(min(count, len(self.message_history))):
                self.message_history.pop()
            
        await interaction.response.send_message(f"Удалено {actual_deleted_count} сообщений из истории.")

    @app_commands.command(name="vote-clear-history", description="Запускает голосование за очистку истории Смешчата чата")
    async def vote_clear_history_command(self, interaction: discord.Interaction):
        """Запускает голосование для очистки истории ИИ чата."""
        if not self.CHANNEL_ID or interaction.channel_id != int(self.CHANNEL_ID):
            await interaction.response.send_message(
                embed=discord.Embed(
                    description="<:Maaaan4x:1431746970564694148> Эту команду можно использовать только в канале Смешчата.",
                    color=discord.Color.red()
                ),
                ephemeral=True
            )
            return

        if self.vote_in_progress:
            await interaction.response.send_message(
                embed=discord.Embed(
                    description="<a:Aware:1423396119366340770> Голосование за очистку истории уже идет.",
                    color=discord.Color.yellow()
                ),
                ephemeral=True
            )
            return

        current_time = time.time()
        if self.last_vote_time and (current_time - self.last_vote_time) < self.VOTE_CLEAR_COOLDOWN_SECONDS:
            remaining_cooldown = int(self.VOTE_CLEAR_COOLDOWN_SECONDS - (current_time - self.last_vote_time))
            minutes = remaining_cooldown // 60
            seconds = remaining_cooldown % 60
            await interaction.response.send_message(
                embed=discord.Embed(
                    description=f"<a:Aware:1423396119366340770> Голосование можно будет начать через {minutes} мин {seconds} сек.",
                    color=discord.Color.orange()
                ),
                ephemeral=True
            )
            return

        class VoteView(discord.ui.View):
            def __init__(self, timeout=None):
                super().__init__(timeout=timeout)
                self.votes = set()

            @discord.ui.button(label="Голосовать", emoji="<a:Nod2x:1496924093243723786>", style=discord.ButtonStyle.primary)
            async def vote_button(self, button_interaction: discord.Interaction, button: discord.ui.Button):
                if button_interaction.user.id not in self.votes:
                    self.votes.add(button_interaction.user.id)
                    embed = discord.Embed(
                        description=f"<a:PeepoClap2x:1496921518729461952> Вы проголосовали! Текущее количество голосов: {len(self.votes)}",
                        color=discord.Color.green()
                    )
                else:
                    embed = discord.Embed(
                        description="<a:Angry1x:1496924448354336843> Вы уже проголосовали!",
                        color=discord.Color.yellow()
                    )
                await button_interaction.response.send_message(embed=embed, ephemeral=True)

        view = VoteView(timeout=None)
        self.vote_in_progress = True
        self.last_vote_time = current_time

        vote_embed = discord.Embed(
            title="<a:VanishMe2x:1496924683679830166> Голосование за очистку истории",
            description=(
                f"**Инициатор:** {interaction.user.mention}\n"
                f"**Необходимо голосов:** {self.MIN_VOTES_TO_CLEAR}\n"
                f"**Время голосования:** {self.VOTE_DURATION_SECONDS // 60} минута\n\n"
                "Нажмите на кнопку ниже, чтобы проголосовать!"
            ),
            color=discord.Color.blue(),
            timestamp=datetime.now()
        )
        vote_embed.set_footer(text="Голосование началось")

        await interaction.response.send_message(embed=vote_embed, view=view)
        original_message = await interaction.original_response()
        
        await asyncio.sleep(self.VOTE_DURATION_SECONDS)
        vote_count = len(view.votes)

        result_embed = discord.Embed(
            title="<:OMEGALUL4x:1431747759622324234> Результаты голосования",
            description=(
                f"**Инициатор:** {interaction.user.mention}\n"
                f"**Проголосовало:** {vote_count}/{self.MIN_VOTES_TO_CLEAR}\n"
            ),
            timestamp=datetime.now()
        )

        if vote_count >= self.MIN_VOTES_TO_CLEAR:
            self.message_history.clear()
            result_embed.color = discord.Color.green()
            result_embed.add_field(
                name="<a:PeepoClap2x:1496921518729461952> Успех!",
                value="История ИИ чата успешно очищена.",
                inline=False
            )
            logger.info(f"История ИИ чата очищена голосованием ({vote_count} голосов)")
        else:
            result_embed.color = discord.Color.red()
            result_embed.add_field(
                name="<a:NOOOO1x:1496925808608936107> Отклонено",
                value="Недостаточно голосов для очистки истории.",
                inline=False
            )
            logger.info(f"Голосование за очистку не прошло ({vote_count}/{self.MIN_VOTES_TO_CLEAR})")

        result_embed.set_footer(text="Голосование завершено")
        await original_message.edit(embed=result_embed, view=None)
        self.vote_in_progress = False

    @app_commands.command(name="set-api-key", description="Меняет API ключ")
    @app_commands.checks.has_permissions(administrator=True)
    async def set_api_key(self, interaction: discord.Interaction, new_api_key: str):
        """Меняет API ключ для AI запросов"""
        self.api_key = new_api_key
        self.config['api'] = new_api_key
        
        # Переинициализация клиента с новым API ключом
        self.openai_client = AsyncOpenAI(
            api_key=new_api_key,
            base_url=self.api_url
        )
        
        self.save_config()
        await interaction.response.send_message("API ключ успешно обновлен", ephemeral=True)

    @app_commands.command(name="set-api-url", description="Меняет URL API")
    @app_commands.checks.has_permissions(administrator=True)
    async def set_api_url(self, interaction: discord.Interaction, new_api_url: str):
        """Меняет URL API для AI запросов"""
        self.api_url = new_api_url
        self.config['api_url'] = new_api_url
        
        # Переинициализация клиента с новым base URL
        self.openai_client = AsyncOpenAI(
            api_key=self.api_key,
            base_url=new_api_url
        )
        
        self.save_config()
        await interaction.response.send_message("URL API успешно обновлен", ephemeral=True)

    @app_commands.command(name="set-channel", description="Устанавливает канал для AI чата")
    @app_commands.checks.has_permissions(administrator=True)
    async def set_channel(self, interaction: discord.Interaction, channel: discord.TextChannel):
        """Устанавливает канал, в котором будет работать AI чат"""
        self.CHANNEL_ID = channel.id
        self.config['channel_id'] = channel.id
        self.save_config()
        await interaction.response.send_message(f"Канал AI чата установлен на {channel.mention}")

    @app_commands.command(name="set-model", description="Настраивает параметры модели AI")
    @app_commands.checks.has_permissions(administrator=True)
    async def set_model(self, interaction: discord.Interaction, model: str = None, temperature: float = None, max_tokens: int = None, top_p: float = None):
        """Устанавливает параметры модели AI"""
        changes = []
        
        if model:
            self.model_config["model"] = model
            changes.append(f"model: {model}")
        
        if temperature is not None:
            self.model_config["temperature"] = max(0.0, min(2.0, temperature))
            changes.append(f"temperature: {self.model_config['temperature']}")
        
        if max_tokens is not None:
            self.model_config["max_tokens"] = max(1, min(8192, max_tokens))
            changes.append(f"max_tokens: {self.model_config['max_tokens']}")
        
        if top_p is not None:
            self.model_config["top_p"] = max(0.0, min(1.0, top_p))
            changes.append(f"top_p: {self.model_config['top_p']}")
        
        if not changes:
            await interaction.response.send_message("Не указаны параметры для изменения.", ephemeral=True)
            return
        
        self.config['model_config'] = self.model_config
        self.save_config()
        
        await interaction.response.send_message(f"Параметры модели обновлены: {', '.join(changes)}")

    @app_commands.command(name="get-model", description="Показывает текущие настройки модели AI")
    async def get_model(self, interaction: discord.Interaction):
        """Показывает текущие настройки модели AI"""
        model_info = "\n".join([f"{k}: {v}" for k, v in self.model_config.items()])
        await interaction.response.send_message(f"Текущие настройки модели:\n```\n{model_info}\n```")
    
    @app_commands.command(name="set-provider", description="Выбрать провайдера (openai или ollama)")
    @app_commands.checks.has_permissions(administrator=True)
    async def set_provider(self, interaction: discord.Interaction, provider: str):
        """Переключает между провайдерами (openai или ollama)"""
        if provider.lower() not in ['openai', 'ollama']:
            await interaction.response.send_message("Неверный провайдер! Используйте 'openai' или 'ollama'.", ephemeral=True)
            return
        
        self.current_provider = provider.lower()
        self.config['current_provider'] = provider.lower()
        self.save_config()
        
        await interaction.response.send_message(f"Провайдер изменен на: {provider.upper()}", ephemeral=False)
    
    @app_commands.command(name="get-provider", description="Показать текущего провайдера и его настройки")
    async def get_provider(self, interaction: discord.Interaction):
        """Показывает текущего провайдера и его настройки"""
        if self.current_provider == 'openai':
            info = f"""**Текущий провайдер:** OpenAI/Groq
**URL API:** {self.api_url}
**Модель:** {self.model_config.get('model', 'unknown')}
**Temperature:** {self.model_config.get('temperature', 'unknown')}
**Max Tokens:** {self.model_config.get('max_tokens', 'unknown')}
**Top P:** {self.model_config.get('top_p', 'unknown')}"""
        else:
            info = f"""**Текущий провайдер:** Ollama
**Provider URL:** {self.ollama_config.get('provider_url', 'unknown')}
**Модель:** {self.ollama_config.get('model', 'unknown')}
**Temperature:** {self.ollama_config.get('temperature', 'unknown')}"""
        
        await interaction.response.send_message(info, ephemeral=False)
    
    @app_commands.command(name="set-ollama-url", description="Установить URL Ollama")
    @app_commands.checks.has_permissions(administrator=True)
    async def set_ollama_url(self, interaction: discord.Interaction, url: str):
        """Устанавливает URL для подключения к Ollama"""
        self.ollama_config['provider_url'] = url
        self.config['ollama_config'] = self.ollama_config
        self.save_config()
        
        await interaction.response.send_message(f"Ollama URL установлен на: **{url}**", ephemeral=True)
    
    @app_commands.command(name="set-ollama-model", description="Установить модель Ollama")
    @app_commands.checks.has_permissions(administrator=True)
    async def set_ollama_model(self, interaction: discord.Interaction, model: str):
        """Устанавливает модель для использования в Ollama"""
        self.ollama_config['model'] = model
        self.config['ollama_config'] = self.ollama_config
        self.save_config()
        
        await interaction.response.send_message(f"Ollama модель установлена на: **{model}**", ephemeral=True)
    
    @app_commands.command(name="set-ollama-temperature", description="Установить температуру Ollama")
    @app_commands.checks.has_permissions(administrator=True)
    async def set_ollama_temperature(self, interaction: discord.Interaction, temperature: float):
        """Устанавливает температуру для Ollama"""
        temp = max(0.0, min(2.0, temperature))
        self.ollama_config['temperature'] = temp
        self.config['ollama_config'] = self.ollama_config
        self.save_config()
        
        await interaction.response.send_message(f"Ollama температура установлена на: **{temp}**", ephemeral=True)
    
    @app_commands.command(name="set-persona", description="Установить персональную персону для общения с ИИ")
    async def set_persona(self, interaction: discord.Interaction, persona: Optional[str] = None, clear: bool = False):
        """Устанавливает персональную персону для пользователя."""
        user_id_str = str(interaction.user.id)
        udata = self.get_user(user_id_str)
        
        embed = discord.Embed(color=discord.Color.blue())
        embed.set_author(name=interaction.user.display_name, icon_url=interaction.user.display_avatar.url)

        if clear:
            udata["persona"] = None
            embed.title = "Персона сброшена"
            embed.description = "Ваша персональная персона была удалена"
            embed.color = discord.Color.red()
        elif persona:
            udata["persona"] = persona
            embed.title = "Персона установлена"
            embed.description = f"Ваша новая персона: **{persona}**"
            embed.color = discord.Color.green()
        else:
            current_persona = udata.get("persona", "Не установлена")
            embed.title = "Текущая персона"
            embed.description = f"Ваша текущая персона: **{current_persona}**"
            embed.color = discord.Color.blue()

        self.save_user_data()
        await interaction.response.send_message(embed=embed)
    
    @app_commands.command(name="get-prompt", description="Показать текущий системный промпт")
    @app_commands.checks.has_permissions(administrator=True)
    async def get_prompt(self, interaction: discord.Interaction):
        """Показывает текущий системный промпт для AI"""
        prompt_to_display = self.PROMPT or "Системный промпт не установлен."
            
        if len(prompt_to_display) > 1900:
            parts = [prompt_to_display[i:i+1900] for i in range(0, len(prompt_to_display), 1900)]
            await interaction.response.send_message(f"Системный промпт (часть 1/{len(parts)}):\n```\n{parts[0]}\n```", ephemeral=True)
            
            for i, part in enumerate(parts[1:], 2):
                await interaction.followup.send(f"Системный промпт (часть {i}/{len(parts)}):\n```\n{part}\n```", ephemeral=True)
        else:
            await interaction.response.send_message(f"Системный промпт:\n```\n{prompt_to_display}\n```", ephemeral=True)

    @app_commands.command(name="set-prompt", description="Установить новый системный промпт (admin only)")
    @app_commands.checks.has_permissions(administrator=True)
    async def set_prompt(self, interaction: discord.Interaction, new_prompt: str):
        """Устанавливает новый системный промпт для AI"""
        old_prompt = self.PROMPT
        self.PROMPT = new_prompt
        self.save_prompt()
        
        logger.info(f"Prompt updated by {interaction.user.name} (old length: {len(old_prompt)}, new length: {len(new_prompt)})")
        await interaction.response.send_message("Системный промпт успешно обновлен!", ephemeral=True)
    
    @app_commands.command(name="save-history", description="Сохраняет историю")
    @app_commands.checks.has_permissions(administrator=True)
    async def save_history(self, interaction: discord.Interaction, filename: str = "history"):
        """Сохраняет историю сообщений в файл"""
        safe_filename = "".join(c for c in filename if c.isalnum() or c in ('_', '-'))
        if not safe_filename:
            safe_filename = "history"
        
        full_filename = f"{safe_filename}.json"
        try:
            with open(full_filename, 'w', encoding='utf-8') as f:
                json.dump(self.message_history, f, ensure_ascii=False, indent=4)
            await interaction.response.send_message(f"История успешно сохранена в файл: `{full_filename}`")
        except Exception as e:
            logger.error(f"Ошибка при сохранении истории в {full_filename}: {e}")
            await interaction.response.send_message(f"Произошла ошибка при сохранении истории: {str(e)}")

    @app_commands.command(name="load-history", description="Загружает историю из файла (только для админов)")
    @app_commands.checks.has_permissions(administrator=True)
    async def load_history(self, interaction: discord.Interaction, filename: str = "history"):
        """Загружает историю сообщений из файла"""
        safe_filename = "".join(c for c in filename if c.isalnum() or c in ('_', '-'))
        if not safe_filename:
            safe_filename = "history"
        full_filename = f"{safe_filename}.json"

        try:
            with open(full_filename, 'r', encoding='utf-8') as f:
                loaded_history = json.load(f)
                if isinstance(loaded_history, list):
                    self.message_history = loaded_history
                    await interaction.response.send_message(f"История успешно загружена из файла: `{full_filename}`")
                else:
                    await interaction.response.send_message(f"Файл `{full_filename}` не содержит корректный формат истории (список).", ephemeral=True)

        except FileNotFoundError:
            await interaction.response.send_message(f"Файл `{full_filename}` не найден.", ephemeral=True)
        except json.JSONDecodeError:
            await interaction.response.send_message(f"Файл `{full_filename}` содержит невалидный JSON.", ephemeral=True)
        except Exception as e:
            logger.error(f"Ошибка при загрузке истории из {full_filename}: {e}")
            await interaction.response.send_message(f"Произошла ошибка при загрузке истории: {str(e)}", ephemeral=True)
    
    @app_commands.command(name="view-global-history", description="Показать глобальную историю")
    @app_commands.checks.has_permissions(administrator=True)
    async def view_global_history(self, interaction: discord.Interaction):
        """Показывает глобальную историю"""
        if not self.global_history:
            await interaction.response.send_message("Глобальная история пуста.", ephemeral=True)
            return
        
        history_text = "\n".join([f"{i+1}. {item}" for i, item in enumerate(self.global_history)])
        
        if len(history_text) > 1900:
            parts = [history_text[i:i+1900] for i in range(0, len(history_text), 1900)]
            await interaction.response.send_message(f"Глобальная история (часть 1/{len(parts)}):\n```\n{parts[0]}\n```", ephemeral=True)
            
            for i, part in enumerate(parts[1:], 2):
                await interaction.followup.send(f"Глобальная история (часть {i}/{len(parts)}):\n```\n{part}\n```", ephemeral=True)
        else:
            await interaction.response.send_message(f"Глобальная история:\n```\n{history_text}\n```", ephemeral=True)
    
    @app_commands.command(name="clear-global-history", description="Очистить глобальную историю")
    @app_commands.checks.has_permissions(administrator=True)
    async def clear_global_history(self, interaction: discord.Interaction):
        """Очищает глобальную историю"""
        self.global_history.clear()
        self.save_global_history()
        await interaction.response.send_message("Глобальная история очищена!", ephemeral=True)
    
    @app_commands.command(name="analyze-image", description="Анализ изображения с помощью AI")
    async def analyze_image(self, interaction: discord.Interaction, question: str, attachment: discord.Attachment = None, url: str = None):
        """Анализирует изображение с помощью AI. Укажите вопрос и либо прикрепите изображение, либо дайте URL."""
        if not attachment and not url:
            await interaction.response.send_message("Пожалуйста, прикрепите изображение или укажите URL, а также задайте вопрос.", ephemeral=True)
            return
        
        await interaction.response.defer(thinking=True, ephemeral=False)
        
        image_data = None
        image_source_info = ""
        
        if attachment:
            if attachment.content_type and attachment.content_type.startswith('image/'):
                image_data = await self.encode_image_from_attachment(attachment)
                image_source_info = f"прикрепленного файла ({attachment.filename})"
            else:
                await interaction.followup.send("Прикрепленный файл не является изображением.", ephemeral=True)
                return
        elif url:
            if re.match(r'https?://\S+\.(?:jpg|jpeg|png|gif|webp|bmp)', url, re.IGNORECASE):
                image_data = await self.encode_image_from_url(url)
                image_source_info = f"URL ({url})"
            else:
                await interaction.followup.send("URL не похож на ссылку на изображение. Убедитесь, что он заканчивается на .jpg, .jpeg, .png, .gif, .webp или .bmp.", ephemeral=True)
                return
        
        if not image_data:
            await interaction.followup.send("Не удалось обработать изображение. Проверьте URL или файл.", ephemeral=True)
            return
        
        try:
            messages_for_analysis = [
                {"role": "system", "content": self.PROMPT},
                {"role": "user", "content": [
                    {"type": "text", "text": question},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_data}"}}
                ]}
            ]
            
            response_text = await self.generate_response(messages_for_analysis)
            
            embed = discord.Embed(title="Анализ изображения", description=response_text, color=discord.Color.blue())
            embed.add_field(name="Вопрос", value=question, inline=False)
            embed.set_footer(text=f"Изображение из {image_source_info}")
            if attachment:
                embed.set_image(url=attachment.url)
            elif url:
                embed.set_image(url=url)

            await interaction.followup.send(embed=embed)

        except Exception as e:
            logger.error(f"Ошибка при анализе изображения: {e}")
            await interaction.followup.send(f"Ошибка при анализе изображения: {str(e)}", ephemeral=True)
    
    @app_commands.command(name="8ball", description="Спросить у шара")
    async def eight_ball(self, interaction: discord.Interaction, query: str):
        """Волшебный шар 8"""
        responses = [
            "Бесспорно.", "Предрешено.", "Никаких сомнений.",
            "Определённо да.", "Можешь быть уверен в этом.",
            "Мне кажется — «да».", "Вероятнее всего.", "Хорошие перспективы.",
            "Знаки говорят — «да».", "Да.", "Пока не ясно, попробуй снова.",
            "Спроси позже.", "Лучше не рассказывать.", "Сейчас нельзя предсказать.",
            "Сконцентрируйся и спроси опять.", "Даже не думай.",
            "Мой ответ — «нет».", "По моим данным — «нет».", "Перспективы не очень хорошие.",
            "Весьма сомнительно.", "Тебе конец.", "Ответ считается положительным.", "Братан, скорее всего все пизда", "Не чел хз хз хз", "Спроси у ГК-РИКИ, может он шарит в этой теме?", "Чувак я так чувствую что if else if else"
        ]
        response = random.choice(responses)
        user = interaction.user
        await interaction.response.send_message(f"💬 {user.mention} спросил(а): {query}\n🎱 Шар отвечает: {response}")

    @app_commands.command(name="quote", description="Случайная фраза")
    async def quote(self, interaction: discord.Interaction):
        """Показывает случайную фразу"""
        quotes = [
            "Такой вот парадокс: мы совершаем подвиги для тех, кому до нас уже нет никакого дела, а им, в свою очередь, это не нужно.",
            "Только тогда, когда комар сядет тебе на яйцо, ты поймёшь, что точность гораздо важнее силы",
            "Я думаю до 1 ноября мы с вами придем на эту трассу на эту красивую, и откроем эту дорогу.",
            "И две тысячи лет - война, война без особых причин.\nВойна - дело молодых, лекарство против морщин.",
            "Либо вы управляете вашим днем, либо день управляет вами",
            "Логика может привести вас от пункта А к пункту Б, а воображение — куда угодно",
            "Oh, mein Gott!",
            "Да. Какая потеря! Теперь снова придется ходить друг к другу в гости, видеть глаза и улыбку того, с кем говоришь, слышать смех, дарить друг другу подарки! Какой ужас! Как мы переживём всё это — даже не знаю! ",
            "Единственное, что можно сказать точно, — мы всё на том же куске скалы, который несётся в пространстве бесконечного космоса… ",
            "Вальсы, твисты, ламбады… Мода меняется. Но моё сердце бьётся только в ритме диско!",
            "Земля не может быть круглой! Ты только представь — ни слонов, ни черепахи… один глупый шар, который болтается в космосе! Так не может быть! Потому что это не интересно!",
            "Иногда случается, что вещи теряют свой смысл. Вот смысл окна, например, чтобы в него смотреть. А порой смотришь в него, а смотреть там нечего… Ничего интересного. Или вот какой смысл умываться по утрам? Чтобы быть бодрым? А какой смысл быть по утрам бодрым? Какой вообще смысл быть по утрам? Непонятно… И непонятно, то ли жизнь всегда была бессмысленной, а ты просто не замечал этого, то ли смысл был, но куда-то затерялся…",
            "Ведь все беды от чего? От того, что каждый в одном и том же видит разное! Разные смыслы вкладывают, и получаются конфликты. А когда будет смысл один, настоящий, все будут жить дружно!",
            "И всех тех, кого коснулась война,\nС головой накрыла слухов дурных волна.",
            "Using 320KG, it is not overloaded, it's peak"
            ]
        response = random.choice(quotes)
        await interaction.response.send_message(response)
    
    @app_commands.command(name="meme", description="Случайный мем из коллекции")
    async def meme(self, interaction: discord.Interaction):
        """ну меме отправляет"""
        memes_path = "memes/"
        
        try:
            meme_files = [f for f in os.listdir(memes_path) 
                          if f.lower().endswith(('.png', '.jpg', '.jpeg', '.gif', '.webp'))]
            
            if not meme_files:
                await interaction.response.send_message("<a:Aware2x:1496923096039292999> В папке с мемами пусто!")
                return
                
            random_meme = random.choice(meme_files)
            meme_path = os.path.join(memes_path, random_meme)
            
            embed = discord.Embed(
                title="<:KEKW:1378391574668378295>",
                description="Случайный мем из нашей коллекции которые предложены участниками сервера (</send-meme:1419059859495845900> <:pepe_elegance:1378459857811669032>)",
                color=discord.Color.green()
            )
            
            with open(meme_path, 'rb') as f:
                file = discord.File(f, filename=random_meme)
                embed.set_image(url=f"attachment://{random_meme}")
                await interaction.response.send_message(embed=embed, file=file)
                
        except FileNotFoundError:
            await interaction.response.send_message("ЖОПА! Мемы не найдены.")
        except Exception as e:
            await interaction.response.send_message(f"Джесси мы все умрем: {str(e)}")

    @app_commands.command(name="avatar", description="Показывает аватар пользователя")
    async def avatar(self, interaction: discord.Interaction, member: discord.Member = None):
        """Показывает аватар пользователя или свой, если пользователь не указан."""
        target_member = member or interaction.user
        if target_member.avatar:
            embed = discord.Embed(title=f"Аватар {target_member.display_name}", color=target_member.color)
            embed.set_image(url=target_member.avatar.url)
            await interaction.response.send_message(embed=embed)
        else:
            await interaction.response.send_message(f"У пользователя {target_member.display_name} стандартный аватар Discord.")


    @app_commands.command(name="devstats", description="Показывает тех. статистику")
    async def stats(self, interaction: discord.Interaction):
        """Показывает техническую статистику бота"""
        current_time = time.time()
        uptime_delta = timedelta(seconds=int(round(current_time - self.start_time)))
        
        try:
            process = psutil.Process(os.getpid())
            cpu_usage = process.cpu_percent(interval=0.1)
            
            memory_info = process.memory_info()
            ram_usage_bytes = memory_info.rss
            ram_usage_mb = round(ram_usage_bytes / (1024 * 1024), 2)

        except Exception as e:
            logger.error(f"Ошибка получения статистики пошутила: {e}")
            cpu_usage = "N/A"
            ram_usage_mb = "N/A"
            
        ping = round(self.bot.latency * 1000)
        
        BOT_VERSION = os.getenv("BOT_VERSION")
        
        stat_message = f"""
        **<a:PeepoClap2x:1496921518729461952> Статистика бота**:
        - **Пинг Discord API**: {ping}мс
        - **Нагрузка на ЦП (процесс)**: {cpu_usage}%
        - **Использование ОЗУ (процесс)**: {ram_usage_mb} МБ
        - **Среда выполнения**: {self.environment}
        - **Операционная система**: {platform.system()} {platform.release()}
        - **Версия бота**: {BOT_VERSION}
        - **Время с запуска**: {str(uptime_delta)}
        - **Количество пользователей в user_data**: {len(self.user_data)}
        """
        await interaction.response.send_message(stat_message, ephemeral=True)

    @app_commands.command(name="create-private-chat", description="Создать приватный AI чат")
    @app_commands.checks.has_role(ALLOWED_ROLE_ID)
    async def create_private_chat(self, interaction: discord.Interaction, name: str):
        """Создает новый приватный AI чат"""
        try:
            category = interaction.guild.get_channel(PRIVATE_CATEGORY_ID)
            if not category:
                await interaction.response.send_message("Ошибка: категория для приватных чатов не найдена!", ephemeral=True)
                return

            overwrites = {
                interaction.guild.default_role: discord.PermissionOverwrite(read_messages=False),
                interaction.user: discord.PermissionOverwrite(read_messages=True, send_messages=True),
                interaction.guild.me: discord.PermissionOverwrite(read_messages=True, send_messages=True)
            }

            mod_role = interaction.guild.get_role(ALLOWED_ROLE_ID)
            if mod_role:
                overwrites[mod_role] = discord.PermissionOverwrite(read_messages=True, send_messages=True)

            channel = await interaction.guild.create_text_channel(
                name=f"private-ai-{name}",
                category=category,
                overwrites=overwrites
            )

            webhook = await channel.create_webhook(name=f"AI Chat - {name}")

            self.private_chats[str(channel.id)] = {
                'owner_id': interaction.user.id,
                'webhook_url': webhook.url,
                'prompt': self.PROMPT,
                'message_history': []
            }

            view = PrivateChatView(owner=interaction.user, channel=channel)
            await channel.send(
                f"Приватный AI чат создан!\nВладелец: {interaction.user.mention}\n"
                f"Используйте кнопки ниже для управления чатом:",
                view=view
            )

            await interaction.response.send_message(f"Приватный чат создан: {channel.mention}", ephemeral=True)

        except Exception as e:
            logger.error(f"Ошибка при создании приватного чата: {e}")
            await interaction.response.send_message(f"Произошла ошибка при создании чата: {str(e)}", ephemeral=True)

async def setup(bot: commands.Bot):
    if not os.path.exists('user_data.json'):
        with open('user_data.json', 'w', encoding='utf-8') as f:
            json.dump({}, f)
    if not os.path.exists('config.json'):
        default_config = {
            "webhook_url": "YOUR_WEBHOOK_URL_HERE",
            "characters": {
                "Крош": {
                    "name": "Крош",
                    "avatar_url": "https://i.imgur.com/your_krosh_image.png"
                },
                "Ёжик": {
                    "name": "Ёжик",
                    "avatar_url": "https://i.imgur.com/your_ezhik_image.png"
                }
            }
        }
        with open('config.json', 'w', encoding='utf-8') as f:
            json.dump(default_config, f, ensure_ascii=False, indent=4)
    
    await bot.add_cog(AiChat(bot))