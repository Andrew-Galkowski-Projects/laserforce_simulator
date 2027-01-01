"""CAL-18: the site an arena belongs to, filled in for the arenas we know."""

from typing import Any

from django.db import migrations, models

_KNOWN = ("Syracuse", "San Marcos", "Loveland")


def fill_sites(apps: Any, schema_editor: Any) -> None:
    ArenaMap = apps.get_model("core", "ArenaMap")
    for site in _KNOWN:
        ArenaMap.objects.filter(site="", name__istartswith=site).update(site=site)


class Migration(migrations.Migration):
    dependencies = [("core", "0006_arenamap_map_key_world_grid")]

    operations = [
        migrations.AddField(
            model_name="arenamap",
            name="site",
            field=models.CharField(blank=True, default="", max_length=100),
        ),
        migrations.RunPython(fill_sites, migrations.RunPython.noop),
    ]
