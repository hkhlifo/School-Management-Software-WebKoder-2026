"""Start recovery windows on the database clock, including pre-existing archives."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def upgrade(session: AsyncSession) -> None:
    for statement in (
        "ALTER TABLE public.tenants ADD COLUMN IF NOT EXISTS archived_at timestamptz",
        "UPDATE public.tenants SET archived_at = now() WHERE status = 'ARCHIVED' AND archived_at IS NULL",
        """CREATE OR REPLACE FUNCTION public.guard_school_archive() RETURNS trigger
           LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
           BEGIN
               IF TG_OP = 'DELETE' THEN
                   IF OLD.status <> 'ARCHIVED' OR OLD.archived_at IS NULL
                      OR OLD.archived_at + interval '720 hours' > clock_timestamp()
                      OR current_setting('app.authorized_purge', true) IS DISTINCT FROM OLD.id::text THEN
                       RAISE EXCEPTION 'School purge is not authorized' USING ERRCODE = '23514';
                   END IF;
                   RETURN OLD;
               END IF;
               IF NEW.status <> 'ARCHIVED' THEN
                   NEW.archived_at := NULL;
               ELSIF TG_OP = 'INSERT' OR OLD.status <> 'ARCHIVED' THEN
                   NEW.archived_at := clock_timestamp();
               ELSE
                   NEW.archived_at := OLD.archived_at;
               END IF;
               RETURN NEW;
           END;
           $$""",
        "DROP TRIGGER IF EXISTS trg_guard_school_archive ON public.tenants",
        """CREATE TRIGGER trg_guard_school_archive BEFORE INSERT OR UPDATE OR DELETE ON public.tenants
           FOR EACH ROW EXECUTE FUNCTION public.guard_school_archive()""",
    ):
        await session.execute(text(statement))
