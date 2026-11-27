# The October 2024 UK trade publication incident

ONS documented a manual error that left detailed trade figures out of date in its Quarterly National Accounts. We compare the actual published national accounts with a separate ONS trade workbook released 45 hours and 10 minutes before the fix. The [audit by series and date window](summary.json) distinguishes current prices from chained-volume measures and counts quarterly and annual cells separately. The [wider comparison](all-quarterly-summary.json) uses fields and dates that could be selected from publications available before the correction.

For 2020 Q1 the national accounts still reported £859 million for EU manufacturing and maintenance services exports. The earlier trade workbook reported £857 million, which the national accounts adopted on 3 October. In the notice-defined windows, 8,295 quarterly values still matched their preceding national accounts edition, disagreed with the then-available trade workbook, and subsequently changed to the workbook value. Both products came from ONS. This retrospective audit concerns one incident.

Download the [study ZIP](../../publication-incident.zip) to inspect every field and reproduce the comparisons. Extract it, then run:

```sh
python reproduce_incident.py verify
python reproduce_incident.py run --out rerun-incident
```

The runner fetches the [seven pinned native releases](sources.json) directly from ONS. The original descriptions and chronologies are in the [QNA archive](https://www.ons.gov.uk/economy/grossdomesticproductgdp/datasets/quarterlynationalaccounts/current) and [Breakdown of Trade archive](https://www.ons.gov.uk/economy/grossdomesticproductgdp/datasets/breakdownoftrade/current).
