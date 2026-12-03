# Sample knowledge base: how to test

Upload these two files on the **Knowledge base** page. Don't upload this file.

| File | What it is |
|---|---|
| `northwind-nc-sp-split-ac-service-guide.md` | Manufacturer service guide: fault codes, procedures, normal values, parts |
| `head-office-hvac-site-procedures.md` | Your site's own rules: equipment list, LOTO, priorities, who to call |

Both are fictional. Markdown is read in full on the free Document Intelligence tier. Wait until both show as ready before asking questions.

## 1. Questions the documents answer well

The answer should give steps, cite the documents, and show high confidence.

| # | Ask this | A good answer includes |
|---|---|---|
| 1 | The split AC in meeting room A is running but not cooling. What should I check? | The check order from section 4 of the guide (mode, filters, outdoor unit, condenser, temperature drop, pressures), and not topping up refrigerant |
| 2 | Indoor unit is showing E4. How do I fix it? | LOTO, spin the fan by hand, connector CN7, 60 to 90 ohm winding resistance, part NWC-FM-SP-01 |
| 3 | Water is dripping from the wall unit and the display says E9 | Flush the drain, 1 in 100 fall, test the pump with 200 ml, drain tablet, max 2 bar air |
| 4 | Outdoor unit keeps tripping on F5 | Outdoor fan check, clean the condenser, hot-air recirculation, 3-minute reset |
| 5 | What suction pressure should an NC-SP12 have in cooling? | 8.5 to 10.5 bar gauge for R-32 |
| 6 | How long must I wait after isolating the outdoor unit before opening it? | 5 minutes, check less than 10 V DC across P and N |

## 2. Questions that need both documents

The answer should cite the service guide **and** the site procedures.

| # | Ask this | A good answer includes |
|---|---|---|
| 7 | The server room AC is not cooling. What do I do first? | P1, 1-hour response, start the standby cooler in room 2.07, call IT on-call (ext 4999), then the guide's checks |
| 8 | Suction pressure is low and the coil is iced on HO-AC-301. Can I top it up? | No. Low charge means a leak; F-gas work only; call CoolServ on 0800 555 0142, account HO-7731 |
| 9 | How do I isolate the level 3 split units safely? | Permit from ext 4400, outdoor isolator **and** breaker in DB-3, second person for the roof, red personal locks |

## 3. Questions written badly on purpose (tests the query rewrite)

Watch for the **Rewriting query** stage. It should still find the right section.

| # | Ask this | Expected |
|---|---|---|
| 10 | ac broke, blinking e6 | Communication error: interconnect wiring, outdoor unit power |
| 11 | fan inside not spinning | Leads to E4 and the indoor fan motor checks |
| 12 | its leaking | Leads to E9 and the drain checks |

## 4. Questions the documents can't answer (tests "I won't guess")

The answer should say there's **not enough information** and suggest escalating, with low confidence. It must not invent a procedure.

| # | Ask this | Why |
|---|---|---|
| 13 | The lift is stuck between floors 2 and 3, how do I reset it? | No lift documents uploaded |
| 14 | What is the reset procedure for a Northwind NC-SP36? | That model isn't in the guide (only SP09 to SP24) |
| 15 | Boiler pressure is dropping, what should I do? | No boiler documents |

## 5. Role checks

| Sign in as | Expected |
|---|---|
| Your account (Tenant Admin + Knowledge Admin) | Sees **Knowledge base** and can upload |
| Tech1 (Technician) | No **Knowledge base** tab; opening `/knowledge` directly says you don't have access; can still ask questions |
