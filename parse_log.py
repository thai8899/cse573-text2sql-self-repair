import re

def parse_evaluation_log(log_path="eval_spider_full.log"):
    with open(log_path, "r") as f:
        log_data = f.read()

    blocks = log_data.split("------------------------------------------------------------------------")
    total_evaluated = 0
    successful_ex = 0
    attempt_1_success = 0
    repair_success = 0

    for block in blocks:
        if "Database:" not in block:
            continue
        total_evaluated += 1
        
        # Check if query passed
        is_success = "--> Result: SUCCESS (EX Match)" in block
        
        # Check attempts required
        attempts = re.findall(r"Attempt (\d+) failed:", block)
        failed_attempts = len(attempts)

        if is_success:
            successful_ex += 1
            if failed_attempts == 0:
                attempt_1_success += 1
            else:
                repair_success += 1

    if total_evaluated == 0:
        print("No evaluated queries found in log file yet.")
        return

    print("==================================================")
    print("           SPIDER BENCHMARK METRICS               ")
    print("==================================================")
    print(f" Total Queries Evaluated:    {total_evaluated}")
    print(f" Execution Matches (EX):     {successful_ex} ({(successful_ex/total_evaluated)*100:.2f}%)")
    print(f" Passed on Attempt 1:        {attempt_1_success} ({(attempt_1_success/total_evaluated)*100:.2f}%)")
    print(f" Recovered via Self-Repair:  {repair_success} ({(repair_success/total_evaluated)*100:.2f}%)")
    print("==================================================")

if __name__ == "__main__":
    parse_evaluation_log()