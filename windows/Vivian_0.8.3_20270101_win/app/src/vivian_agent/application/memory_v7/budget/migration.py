"""V10 declaration only. V06 owns migration numbering and the transaction."""

STATEMENTS = (
    """
    CREATE TABLE v10_background_budget (
        project_id TEXT NOT NULL,
        job_id TEXT NOT NULL,
        purpose TEXT NOT NULL CHECK (purpose IN ('review', 'research', 'train')),
        reserved_day TEXT NOT NULL,
        maximum INTEGER NOT NULL CHECK (maximum > 0),
        state TEXT NOT NULL CHECK (state IN ('reserved', 'uncertain', 'settled')),
        actual INTEGER,
        PRIMARY KEY (project_id, job_id),
        CHECK ((state = 'settled') = (actual IS NOT NULL)),
        CHECK (actual BETWEEN 0 AND maximum)
    ) STRICT
    """,
    "CREATE INDEX v10_budget_month ON v10_background_budget(substr(reserved_day, 1, 7))",
    "CREATE INDEX v10_budget_uncertain ON v10_background_budget(state) WHERE state='uncertain'",
)
