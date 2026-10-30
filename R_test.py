import numpy as np
import matplotlib.pyplot as plt

# Box-Muller 變換函數
def box_muller():
    # 生成兩個獨立的均勻分佈隨機變數 U1 和 U2
    U1, U2 = np.random.uniform(0, 1, 2)  
    Z1 = np.sqrt(-2 * np.log(U1)) * np.cos(2 * np.pi * U2)  # 生成第一個標準正態隨機變數
    Z2 = np.sqrt(-2 * np.log(U1)) * np.sin(2 * np.pi * U2)  # 生成第二個標準正態隨機變數
    return Z1, Z2  # 返回兩個隨機變數

# 生成 1000 組標準正態隨機變數
samples = np.array([box_muller() for _ in range(5000)]).flatten()

# 繪製生成的標準正態分佈隨機變數的直方圖
plt.hist(samples, bins=30, density=True, alpha=0.6, color='b')

# 加上正態分佈的理論曲線
x = np.linspace(-4, 4, 100)
plt.plot(x, (1/np.sqrt(2 * np.pi)) * np.exp(-0.5 * x**2), 'r', linewidth=2)

# 顯示標題和標籤
plt.title("Box-Muller 生成的標準正態分佈")
plt.xlabel("值")
plt.ylabel("密度")

plt.show()
a=100   