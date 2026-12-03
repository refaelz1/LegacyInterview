# Benchmark: two bugs, depth 5, refactoring enabled

## What was tested
- Repository: `boltons` (`https://github.com/mahmoud/boltons`)
- Bugs: 2
- Depth: 5
- Refactoring: enabled
- Run status: interrupted after roughly 10 minutes

## Observed bottleneck
Test generation repeatedly returned unsupported arguments: custom `Flag(...)` objects, lambdas, callback and keyword combinations, and other non-literal inputs. `_is_supported_test_args` rejected them and the pipeline retried.

## Time pattern
- Clone and file mapping: seconds
- Candidate selection: roughly 10 seconds
- Bug injection: seconds to a few attempts
- Test generation: repeated 5–20 second calls
- Full run: interrupted after roughly 10 minutes

## Improvements applied or identified
1. Pre-filter candidate functions with primitive signatures and no `*args`, `**kwargs`, lambdas, or more than four parameters.
2. Generate tests once, execute them locally, and reuse valid cases.
3. Generate bugs from verified test cases and original outputs.
4. Prefer simple templates: off-by-one, comparison, initialization, aggregation, fallback.
5. Limit retries and candidate fallbacks.
6. Record timing per graph node and LLM call usage.

## Benchmark command
```powershell
$env:BENCHMARK_REPOSITORY="https://github.com/mahmoud/boltons"
$env:BENCHMARK_NUM_BUGS="2"
$env:BENCHMARK_DEPTH="5"
$env:BENCHMARK_REFACTORING="1"
py -3.14 benchmark_challenge_generation.py
```

## Suggested target
- 90% or better first-attempt success across 20 runs.
- Median generation below 2 minutes.
- Maximum one test retry and one candidate fallback.
