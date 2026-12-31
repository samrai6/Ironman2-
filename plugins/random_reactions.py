import logging
import random

from pyrogram import Client, filters
from info import EMOJI_MODE, REACTIONS

logger = logging.getLogger(__name__)


@Client.on_message(filters.channel, group=20)
async def random_channel_reaction(client, message):
    """Add one random configured reaction to every new channel post."""
    if not EMOJI_MODE or not REACTIONS or not message or not message.id:
        return

    try:
        allowed = getattr(message.chat, "available_reactions", None)
        candidates = REACTIONS
        if allowed is not None and not getattr(allowed, "all_are_enabled", False):
            allowed_emojis = {
                reaction.emoji
                for reaction in (getattr(allowed, "reactions", None) or [])
                if getattr(reaction, "emoji", None)
            }
            candidates = [emoji for emoji in REACTIONS if emoji in allowed_emojis]
            if not candidates:
                logger.debug("No configured reactions are enabled in channel %s", message.chat.id)
                return

        emoji = random.choice(candidates)
        await client.send_reaction(
            chat_id=message.chat.id,
            message_id=message.id,
            emoji=emoji
        )
        logger.info(
            "Added random reaction %s to channel %s message %s",
            emoji,
            message.chat.id,
            message.id
        )
    except Exception as error:
        if error.__class__.__name__ == "ReactionInvalid":
            logger.warning("Skipping unsupported reaction %s in channel %s", emoji, message.chat.id)
            return
        logger.exception(
            "Could not react to channel %s message %s. "
            "Check that reactions are enabled and the bot is allowed to react.",
            getattr(message.chat, "id", "unknown"),
            getattr(message, "id", "unknown")
        )
