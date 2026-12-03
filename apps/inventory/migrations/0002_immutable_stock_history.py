from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("inventory", "0001_initial")]
    operations = [
        migrations.RunSQL(
            sql="""
        CREATE FUNCTION inventory_protect_history() RETURNS trigger AS $$
        BEGIN
          RAISE EXCEPTION 'Stock history is append-only.';
        END;
        $$ LANGUAGE plpgsql;
        CREATE TRIGGER inventory_movement_immutable
          BEFORE UPDATE OR DELETE ON inventory_stockmovement
          FOR EACH ROW EXECUTE FUNCTION inventory_protect_history();
        CREATE TRIGGER inventory_receipt_line_immutable
          BEFORE UPDATE OR DELETE ON inventory_goodsreceiptline
          FOR EACH ROW EXECUTE FUNCTION inventory_protect_history();
        """,
            reverse_sql="""
        DROP TRIGGER inventory_movement_immutable ON inventory_stockmovement;
        DROP TRIGGER inventory_receipt_line_immutable ON inventory_goodsreceiptline;
        DROP FUNCTION inventory_protect_history();
        """,
        )
    ]
