import time
import pyautogui

# 保留紧急终止机制
pyautogui.FAILSAFE = True
agent-test
input("按回车后，将鼠标移动到实验网页的文本输入框")

time.sleep(5)

# 获取目标的屏幕坐标
x, y = pyautogui.position()

print(f"目标坐标: ({x}, {y})")

# 点击输入框
pyautogui.click(x, y)

# 输入测试文本
pyautogui.write("agent-test")