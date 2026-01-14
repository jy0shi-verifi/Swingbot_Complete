import os

file_path = 'main_autopilot.py'

with open(file_path, 'r') as f:
    lines = f.readlines()

new_lines = []
for line in lines:
    # Replace the BUY block with the Dual Block
    if "if signal == 'BUY':" in line:
        indent = line.split('if')[0] # Capture indentation
        new_lines.append(f"{indent}if signal == 'BUY':\n")
        new_lines.append(f"{indent}    print(f'🚀 Long Signal detected for {{ticker}}')\n")
        new_lines.append(f"{indent}    alpaca.submit_order(symbol=ticker, qty=qty, side='buy', type='market', time_in_force='gtc')\n")
        new_lines.append(f"{indent}elif signal == 'SELL_SHORT':\n")
        new_lines.append(f"{indent}    print(f'📉 Short Signal detected for {{ticker}}')\n")
        new_lines.append(f"{indent}    alpaca.submit_order(symbol=ticker, qty=qty, side='sell', type='market', time_in_force='gtc')\n")

    # Remove the original specific buy lines to avoid duplicates, 
    # but keep everything else. This is a simple safe patch.
    elif "alpaca.submit_order(symbol=ticker, qty=qty, side='buy'" in line:
        continue 
    else:
        new_lines.append(line)

with open(file_path, 'w') as f:
    f.writelines(new_lines)

print("✅ Successfully patched main_autopilot.py for Shorting!")
