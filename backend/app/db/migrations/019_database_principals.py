"""Protected database principal registry for the 02E cutover."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def upgrade(session: AsyncSession) -> None:
    statements = (
        "CREATE SCHEMA erp_identity",
        "REVOKE ALL ON SCHEMA erp_identity FROM PUBLIC",
        """CREATE TABLE erp_identity.cutover (
            id boolean PRIMARY KEY CHECK (id),
            enabled boolean NOT NULL
        )""",
        "INSERT INTO erp_identity.cutover VALUES (true, false)",
        """CREATE FUNCTION erp_identity.ready() RETURNS boolean
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
            AS $ready$ SELECT enabled FROM erp_identity.cutover WHERE id $ready$""",
        "REVOKE ALL ON FUNCTION erp_identity.ready() FROM PUBLIC",
        """CREATE TABLE erp_identity.principals (
            role_oid oid PRIMARY KEY,
            purpose text NOT NULL CHECK (purpose IN ('school', 'worker', 'login', 'platform_login', 'platform', 'token')),
            school_id varchar(50) REFERENCES public.schools(id),
            tenant_id uuid REFERENCES public.tenants(id),
            enabled boolean NOT NULL DEFAULT true,
            CHECK ((purpose IN ('school', 'worker') AND school_id IS NOT NULL AND tenant_id IS NOT NULL)
                OR (purpose IN ('login', 'platform_login', 'platform', 'token')
                    AND school_id IS NULL AND tenant_id IS NULL))
        )""",
        """CREATE FUNCTION erp_identity.scope()
            RETURNS TABLE(purpose text, school_id varchar, tenant_id uuid)
            LANGUAGE sql STABLE SECURITY DEFINER
            SET search_path = pg_catalog, pg_temp
            AS $scope$
                SELECT p.purpose, p.school_id, p.tenant_id
                FROM erp_identity.principals p
                JOIN pg_catalog.pg_roles r ON r.oid = p.role_oid
                WHERE r.rolname = session_user AND r.rolcanlogin AND p.enabled
            $scope$""",
        "REVOKE ALL ON FUNCTION erp_identity.scope() FROM PUBLIC",
        """CREATE FUNCTION erp_identity.lookup_school_login(identifier text, normalized text, requested_school text, by_admission boolean)
            RETURNS SETOF public.users
            LANGUAGE sql STABLE SECURITY DEFINER
            SET search_path = pg_catalog, pg_temp
            AS $login$
                WITH matches AS MATERIALIZED (
                    SELECT u.*
                    FROM public.users u
                    WHERE u.school_id IS NOT NULL AND u.user_type <> 'super_admin'
                      AND (requested_school IS NULL OR u.school_id = requested_school)
                      AND (lower(u.email) = identifier OR lower(u.username) = identifier
                          OR lower(u.normalized_email) = normalized
                          OR (by_admission AND u.user_type = 'student' AND EXISTS (
                              SELECT 1 FROM public.student_profiles sp
                              WHERE sp.user_id = u.id AND sp.school_id = u.school_id
                                AND lower(sp.admission_number) = identifier
                          )))
                    LIMIT 2
                )
                SELECT matches.* FROM matches WHERE (SELECT count(*) FROM matches) = 1
            $login$""",
        "REVOKE ALL ON FUNCTION erp_identity.lookup_school_login(text, text, text, boolean) FROM PUBLIC",
        """CREATE FUNCTION erp_identity.lookup_platform_login(normalized text, original text)
            RETURNS SETOF public.users
            LANGUAGE sql STABLE SECURITY DEFINER
            SET search_path = pg_catalog, pg_temp
            AS $login$
                SELECT u.* FROM public.users u
                WHERE u.school_id IS NULL AND u.user_type = 'super_admin'
                    AND (u.normalized_email = normalized OR u.email = original)
                ORDER BY (u.normalized_email = normalized) DESC NULLS LAST, u.id
                LIMIT 1
            $login$""",
        "REVOKE ALL ON FUNCTION erp_identity.lookup_platform_login(text, text) FROM PUBLIC",
    )
    for statement in statements:
        await session.execute(text(statement))
