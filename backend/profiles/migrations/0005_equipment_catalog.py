from django.db import migrations


CODES = (
    "stove oven microwave air_fryer blender food_processor toaster kettle grill "
    "pressure_cooker rice_cooker slow_cooker frying_pan saucepan large_pot "
    "baking_tray hand_mixer kitchen_scale refrigerator freezer"
)


def populate(apps, schema_editor):
    equipment = apps.get_model("profiles", "Equipment")
    equipment.objects.using(schema_editor.connection.alias).bulk_create(
        [equipment(code=code) for code in CODES.split()], ignore_conflicts=True
    )


class Migration(migrations.Migration):
    dependencies = [("profiles", "0004_kitchen_schedule")]
    operations = [migrations.RunPython(populate, migrations.RunPython.noop)]
