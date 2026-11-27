# Team Decisions

## Roles

| Member | Role | Requirements |
| Feby Johnrel Malbino | Project lead / architect | R3, R4 |
| Mike Ceazar Diongzon | API developer | R5, R6, R7 |
| Joviet Getalla | Data integration engineer | R1, R2, R9, R10 |
| Jason Bulay-og | Security engineer | R11-R16 |
| Jhon Rex Bucar | Front-end / QA developer | R8, R17 |

## Decisions

| # | Decision | Choice | Reason |
| 1 | Track / team size | Track A, group of 5 | Starter kit provided |
| 2 | Stack | Python 3 + Flask + SQLite; HTML/CSS/JS frontend | Recommended stack in the guide |
| 3 | LOA students (e.g. 2025-81367 Ana Morales) | Registrar status LOA gives HOLD in the Registrar office, reason: "On leave of absence - clearance not applicable until re-enrolled". Other offices are still computed normally. | A student on leave is not enrolled this term |
| 4 | Emerging tech (R4, group needs 2) | QR clearance slip + mobile-friendly PWA | Easy to build with plain HTML/JS; fits phone use |
| 5 | User roles (R12) | student, staff, admin | Group needs 3 roles |
| 6 | Clearance deadline (R6) | N = 5 working days, skipping weekends and PH holidays | Adjust if the instructor says otherwise |
| 7 | Branching | Each member works on feature/<role>-<task> and merges with a pull request | Keeps history clean and shows who built what |
| 8 | Secrets | Only in .env, never committed. The starter demo key is for starter files only | -10 points if a secret is in Git history |