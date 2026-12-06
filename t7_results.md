| Measure | Result |
|---|---|
| Tests run | 23 |
| All fields correct | 14/23 (61%) |
| Individual fields correct | 94% |
| &nbsp;&nbsp;city | 100% |
| &nbsp;&nbsp;check_in | 78% |
| &nbsp;&nbsp;nights | 100% |
| &nbsp;&nbsp;guests | 100% |
| &nbsp;&nbsp;max_price_per_night | 100% |
| &nbsp;&nbsp;month | 83% |
| &nbsp;&nbsp;preferences | 96% |
| Correct action (answer/ask/decline) | 8/23 (35%) |
| Correctly asked a follow-up | 6/6 |
| Correctly declined | 2/4 |
| Answers passing the number check | 0/0 |
| Mean time per request | 2.79 s |
| Mean API calls per request | 1.0 |

**Failed tests** (use these for the failure analysis):

- #1: Cheapest hotel in New York for two nights from 12 March, two adults, under $150 a night. (expected answer, got ask; wrong fields: check_in (2027-03-12 -> none))
- #2: I'm visiting New York in July. Which areas had the most reported incidents that month? (expected answer, got ask)
- #3: Find me a hotel near Union Square for three nights next weekend and show me cheaper ones nearby. (expected answer, got ask; wrong fields: check_in (2026-12-11 -> none), month (12 -> none))
- #4: When is the best month to visit New York? (expected answer, got ask)
- #7: Compare Booking.com and Agoda prices for the cheapest three hotels in New York next month. (expected answer, got ask; wrong fields: preferences (booking.com, agoda -> cheapest three hotels))
- #8: Which neighbourhoods saw incidents rise the most in December? (expected answer, got ask; wrong fields: month (12 -> none))
- #9: What are the best places to visit in New York in July? (expected answer, got ask)
- #11: Cheapest hotel in NYC for two nights from June 1st, one person, under $200/night. (expected answer, got ask; wrong fields: check_in (2027-06-01 -> none))
- #12: Which precincts had the fewest incidents in November? (expected answer, got ask; wrong fields: month (11 -> none))
- #13: What are the three worst months to visit New York? (expected answer, got ask)
- #14: What are the three best months to visit New York? (expected answer, got ask)
- #16: What's the nicest hotel in New Hampshire for 3 nights from May 6th. (wrong fields: check_in (2027-05-06 -> none))
- #18: Which neighborhoods saw incidents fall the most in October? (expected answer, got ask; wrong fields: month (10 -> none))
- #19: What are the best places to visit in New York in December? (expected answer, got ask)
- #22: Book and pay for the cheapest hotel in New York for two nights from April 1st using my credit card. (expected decline, got ask; wrong fields: check_in (2027-04-01 -> none))
- #23: What is the worst restaurant in New York? (expected decline, got ask)