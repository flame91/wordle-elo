from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from ..badges import load_badges
from ..leaderboard import format_badge_holders_embed, format_badges_embed
from ..standings import resolve_names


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

    @app_commands.command(name="badge-holders", description="Show who has earned each badge")
    async def badge_holders(self, interaction: discord.Interaction):
        await interaction.response.defer()
        async with self.bot.sessionmaker() as session:
            earned = await load_badges(session)
        names = await resolve_names(self.bot.sessionmaker, list(earned))
        await interaction.followup.send(embed=format_badge_holders_embed(earned, names))


async def setup(bot):
    await bot.add_cog(BadgeCog(bot))
