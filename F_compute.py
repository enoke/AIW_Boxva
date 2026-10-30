from pandas.core.frame import DataFrame
import pandas as pd
import numpy as np
import talib
import matplotlib.pyplot as plt 
import matplotlib.gridspec as gridspec#分割子图 
import os
import shutil
import copy
from datetime import datetime,timedelta

first_bucket=300000
money_unit=150000
point=200
point_value=160
months=36
for i in range(0,months):
    Fs=int(first_bucket/money_unit)
    first_bucket=first_bucket+Fs*point*point_value
final=Fs
    