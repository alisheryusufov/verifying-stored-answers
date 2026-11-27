# Data sources and attribution

## United Kingdom Office for National Statistics

Contains public sector information licensed under the Open Government Licence v3.0. Office for National Statistics, Crown copyright. The data are the publisher's historical editions. The interpretation and experimental services are the authors' work. [ONS terms](https://www.ons.gov.uk/help/terms-conditions) · [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/)

The 2017 and 2019 cases use the United Kingdom Economic Accounts balance-of-payments tables, editions 5/6 and 20/21. The October 2024 case uses the Breakdown of Trade editions 5/7, with edition 6 recording the intermediate release. The July 2025 case uses editions 10/11. The reference tables retain the original units and edition labels. [UK Economic Accounts version history](https://www.ons.gov.uk/economy/nationalaccounts/uksectoraccounts/datasets/unitedkingdomeconomicaccountsbalanceofpaymentscurrentaccount/current) · [Breakdown of Trade version history](https://www.ons.gov.uk/economy/grossdomesticproductgdp/datasets/breakdownoftrade/current)

`public-data/ons-sources.json` names all nine native publisher downloads with their original SHA-256 values and sizes. For the four legacy XLS files, the portable sheet JSON includes each worksheet, its dimensions and every populated cell. Cell addresses use Excel's A1 notation. Cell types follow xlrd (1 text, 2 number, 3 Excel date serial, 4 Boolean, 5 error). Formula cells carry their saved value. The workbook's date mode is retained. For the five newer XLSX editions the portable copies preserve every ZIP part except for a producer save-location value in workbook.xml. All worksheets, formulas, styles and cached numbers are byte-identical to the publisher's parts. To download the nine original, unmodified files, run `python fetch_ons.py`. The calculations used by the two studies run offline.

## United States Bureau of Labor Statistics

The occupational experiment uses the original U.S. Bureau of Labor Statistics correction workbook for the 2016–26 employment projections. Original/revised values are thousands of projected jobs in the 16 selected occupations. The complete workbook is included in its original bytes under `artifacts/blocksys-strong-evidence-v1/transfer/`. [Correction notice](https://www.bls.gov/bls/errata/employment-projections-2016-26-corrections.htm) · [Native workbook](https://www.bls.gov/bls/errata/employment-projections-2016-26-corrections.xlsx)

The separate hours-worked case uses the June 2024 correction of labor productivity and costs. The package includes all six tables from the correction notice; the inventory records the URLs and hashes of the notice and the original release. The experimental scores cover the 17 BLS quarters selected by the earlier study. The later occupational-projections experiment uses different data. [Hours-worked correction notice](https://www.bls.gov/bls/errata/corrected-hours-worked-and-labor-productivity-for-labor-productivity-and-costs.htm) · [Earlier release](https://www.bls.gov/news.release/archives/prod2_03072024.htm)

BLS describes its published statistical data as public domain. The Bureau requests attribution. [BLS copyright information](https://www.bls.gov/opub/copyright-information.htm)
