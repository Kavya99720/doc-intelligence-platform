# Model response examples (hand-written)

The files in this folder are **hand-written examples** of what a model might
return. They are **not recordings** of real model output. They were written by
hand to exercise the parsing, validation and retry code, and they describe
fictional invoices only.

| file | what it shows |
|---|---|
| `valid.json` | a clean, valid answer |
| `fenced.txt` | valid JSON wrapped in a markdown code fence |
| `wrong_type.json` | an amount given as an object instead of a number or string |
| `missing_field.json` | most fields absent |
| `extra_keys.json` | valid answer with unknown extra keys (they must be dropped) |
| `string_amounts.json` | amounts and dates as strings, some unusable |
| `non_json.txt` | prose instead of JSON |
| `json_array.json` | JSON, but an array and not an object |

Nothing here says how a real model behaves. Real behaviour is measured only by
running `scripts/evaluate.py`, which is run by a person.
