"""ANG-01a — django-filter allowlists for the Team / Player list endpoints (ADR-0039).

Applied to the ``list`` action only (``ListOnlyFilterMixin``). Unknown query
params are ignored; a typed filter with an unparseable value is a 400.
"""

from __future__ import annotations

from django.db.models import QuerySet
from django_filters import rest_framework as filters

from teams.models import Player, Team


def _declared_only(queryset: QuerySet, name: str, value: bool) -> QuerySet:
    # The exclusion itself lives in `filter_queryset` so it also applies when
    # the param is absent; this method only declares the param.
    return queryset


class TeamFilterSet(filters.FilterSet):
    name = filters.CharFilter(lookup_expr="icontains")
    include_free_agents = filters.BooleanFilter(method=_declared_only)
    include_imported = filters.BooleanFilter(method=_declared_only)

    class Meta:
        model = Team
        fields = ["name", "include_free_agents", "include_imported"]

    def filter_queryset(self, queryset: QuerySet[Team]) -> QuerySet[Team]:
        """Exclude every free-agent pool Team unless ``?include_free_agents=true``,
        and every Imported Team unless ``?include_imported=true`` (IMPORT-06).

        "Free-agent pool" is exactly ``Team.objects.regular()``'s complement —
        the global "Free Agents" Team plus every per-League pool — matching the
        HTML ``team_list``.
        """
        queryset = super().filter_queryset(queryset)
        if self.form.cleaned_data.get("include_free_agents") is not True:
            queryset = queryset.filter(pk__in=Team.objects.regular().values("pk"))
        if self.form.cleaned_data.get("include_imported") is not True:
            queryset = queryset.filter(is_imported=False)
        return queryset


class PlayerFilterSet(filters.FilterSet):
    # A foreign / nonexistent team id yields an empty page, never a 404 — the
    # base queryset is already ownership-scoped, so nothing leaks.
    team = filters.NumberFilter(field_name="team")
    name = filters.CharFilter(lookup_expr="icontains")
    include_imported = filters.BooleanFilter(method=_declared_only)

    class Meta:
        model = Player
        fields = ["team", "name", "include_imported"]

    def filter_queryset(self, queryset: QuerySet[Player]) -> QuerySet[Player]:
        """Exclude players on an Imported Team unless ``?include_imported=true``
        (IMPORT-06); ``?team=`` alone does not lift it."""
        queryset = super().filter_queryset(queryset)
        if self.form.cleaned_data.get("include_imported") is not True:
            queryset = queryset.filter(team__is_imported=False)
        return queryset
