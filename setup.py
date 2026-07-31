from setuptools import setup


setup(
    name='cldfbench_didxazageneral',
    py_modules=['cldfbench_didxazageneral'],
    include_package_data=True,
    zip_safe=False,
    entry_points={
        'cldfbench.dataset': [
            'didxazageneral=cldfbench_didxazageneral:Dataset',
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
