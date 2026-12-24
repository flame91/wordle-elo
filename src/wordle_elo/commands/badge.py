from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from ..badges import load_badges
from ..leaderboard import format_badges_embed


class BadgeCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="badge", description="Show earned badges and how to get the rest")
    @app_commands.describe(user="Optional: another member to look up")
    async def badge(
        self,
        interaction: discord.Interaction,
        user: discord.Member | None = None,
    ):
        target = user or interaction.user
        await interaction.response.defer()
        async with self.bot.sessionmaker() as session:
            earned = await load_badges(session)
        await interaction.followup.send(
            embed=format_badges_embed(target.display_name, earned.get(target.id, {}))
        )


async def setup(bot):
    await bot.add_cog(BadgeCog(bot))
