from setuptools import setup


setup(
    name='cldfbench_juchitanzapotec',
    py_modules=['cldfbench_juchitanzapotec'],
    include_package_data=True,
    zip_safe=False,
    entry_points={
        'cldfbench.dataset': [
            'juchitanzapotec=cldfbench_juchitanzapotec:Dataset',
        ]
    },
    install_requires=[
        'cldfbench[glottolog]',
        'pydictionaria',
    ],
    extras_require={
        'test': [
            'pytest-cldf',
        ],
    },
)
