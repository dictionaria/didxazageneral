import pathlib
import re
import sqlite3
from collections import ChainMap, Counter, defaultdict, namedtuple
from functools import partial
from itertools import groupby, islice
from string import Template

from cldfbench import CLDFSpec, Dataset as BaseDataset
from csvw.utils import slug
from pydictionaria import sfm2cldf


def collect_text_values(sql_textvalues):
    text = defaultdict(lambda: defaultdict(list))
    for text_id, language_id, content in sql_textvalues:
        text[text_id][language_id].append(content)
    return text


def collect_text_attribution(sql_text_attribution):
    text_attribution = defaultdict(set)
    for text_id, contributor_id in sql_text_attribution:
        text_attribution[text_id].add(contributor_id)
    return text_attribution


def collect_entry_attribution(sql_entry_attribution):
    entry_attribution = defaultdict(set)
    for entry_id, contributor_id in sql_entry_attribution:
        entry_attribution[entry_id].add(contributor_id)
    return entry_attribution


def get_pos_descriptions(text, sql_pos_tags, log):
    def _get_pos_text(pos_id, text_id):
        pos = text.get(text_id, {}).get('en')
        if pos:
            assert len(pos) == 1
            return pos[0]
        else:
            log.warn(f'pos_id {pos_id}: no English PoS tag found')
            return pos_id

    return {
        pos_id: _get_pos_text(pos_id, text_id)
        for pos_id, text_id in sql_pos_tags}


def get_pos_graph(sql_pos_parents):
    return {
        pos_id: parent_id
        for pos_id, parent_id in sql_pos_parents
        if parent_id}


def get_pos_root(pos_graph, pos_id):
    while pos_id in pos_graph:
        pos_id = pos_graph[pos_id]
    return pos_id


class EntryIDMaker:
    def __init__(self):
        self._previous = set()

    def make_id(self, original_id):
        normalised = slug(original_id)
        new_id = normalised
        no = 1
        while new_id in self._previous:
            no += 1
            new_id = f'{normalised}-{no}'
        self._previous.add(new_id)
        return new_id


def collect_entries(
    sql_entries, text, language_id, pos_graph, entry_attribution, log,
):
    entries = []
    entry_id_map = {}
    id_maker = EntryIDMaker()
    for entry_id, headword_text_id, pos_id, _ in sql_entries:
        if not pos_id:
            log.error(
                f'entry {entry_id}:'
                ' dropped due to missing part of speech')
            continue
        pos_root_id = get_pos_root(pos_graph, pos_id)
        alfabetos_populares = text[headword_text_id]['jz_ap']
        if not alfabetos_populares:
            log.error(
                f'entry {entry_id}:'
                ' dropped due to missing alfabetos populares transcription')
            continue
        assert len(alfabetos_populares) == 1, f'entry {entry_id}'
        new_id = id_maker.make_id(entry_id)
        entry_id_map[entry_id] = new_id
        pdlmas = text[headword_text_id]['jz_pdlma']
        assert len(pdlmas) == 1
        attrib = sorted(entry_attribution.get(entry_id) or ())
        entries.append({
            'ID': new_id,
            'Language_ID': language_id,
            'Headword': alfabetos_populares[0],
            'Part_Of_Speech': pos_root_id,
            'PDLMA': pdlmas[0],
            'Additional_Information': pos_id if pos_id != pos_root_id else '',
            'Attribution': attrib,
        })
    return entries, entry_id_map


def field_noop(_text, _text_id):
    # function intentionally left blank
    return ()


def meaning_description(text, text_id):
    # XXX: some senses also have a `jz_ap` description.
    yield 'Description', '; '.join(text[text_id]['en'])
    if 'sp' in text[text_id]:
        yield 'alt_translation1', '; '.join(text[text_id]['sp'])


def etymology(log, text, text_id):
    jz_pdlma = text[text_id].get('jz_pdlma', ())
    sp = text[text_id].get('sp', ())
    if jz_pdlma and sp:
        yield 'Etymology', '{}; {}'.format('; '.join(jz_pdlma), '; '.join(sp))
    elif jz_pdlma:
        yield 'Etymology', '; '.join(jz_pdlma)
    elif sp:
        yield 'Etymology', '; '.join(sp)
    else:
        log.warn(
            f'ETYMX: text_id {text_id}: expected text value for jz_pdlma or sp')


def cultural_notes(log, text, text_id):
    if (textvalues := text.get(text_id)):
        assert len(textvalues) == 1, 'CULTX: text_id {}: multiple values {}'.format(
            text_id, ', '.join(textvalues))
        yield 'Cultural_Notes', '; '.join(textvalues['sp'])
    else:
        log.warn(f'CULTX: text_id {text_id}: missing values')


def simple_field(column_name, language_id, text, text_id):
    assert text[text_id], f'{column_name}: text_id {text_id}: missing value'
    assert len(text[text_id]) == 1, '{}: text_id {}: multiple values {}'.format(
        column_name, text_id, ', '.join(text[text_id]))
    yield column_name, '; '.join(text[text_id][language_id])


def translated_field(column_name, text, text_id):
    jz_pdlma = '; '.join(text[text_id]['jz_pdlma'])
    en = '; '.join(text[text_id].get('en', ()))
    sp = '; '.join(text[text_id].get('sp', ()))
    if en and sp:
        val = f'{jz_pdlma} ‘{en}’ / ‘{sp}’'
    elif en or sp:
        val = f'{jz_pdlma} ‘{en or sp}’'
    else:
        val = jz_pdlma
    yield column_name, val


phonetic_repr = partial(simple_field, 'Phonetic', 'jz_pdlma_sur')
variant = partial(simple_field, 'Variant', 'jz_pdlma')
semantic_domain = partial(simple_field, 'Semantic_Domain', 'mixed')
potential = partial(simple_field, 'Potential', 'jz_pdlma')
habitual = partial(simple_field, 'Habitual', 'jz_pdlma')
completive = partial(simple_field, 'Completive', 'jz_pdlma')
future = partial(simple_field, 'Future', 'jz_pdlma')
progressive = partial(simple_field, 'Progressive', 'jz_pdlma')
counterfactual = partial(simple_field, 'Counterfactual', 'jz_pdlma')
andative = partial(simple_field, 'Andative', 'jz_pdlma')
similative = partial(translated_field, 'Similative')
spr = partial(simple_field, 'SPR', 'jz_pdlma')
more_active = partial(translated_field, 'More_Active')
less_active = partial(translated_field, 'Less_Active')
participle = partial(translated_field, 'Participle')
pseudo_participle = partial(translated_field, 'Pseudo_Participle')
causative = partial(translated_field, 'Causative')
conversive = partial(translated_field, 'Conversive')
perfect = partial(simple_field, 'Perfect', 'jz_pdlma')
versive = partial(translated_field, 'Versive')
# XXX: maybe this should be a proper array field?
subordinator = partial(simple_field, 'Subordinator', 'jz_pdlma')


def collect_senses(
    sql_senses, sql_sense_fields, entry_id_map, text, text_attribution, log,
):
    # no values in current sample:
    #   'CMTSX_DIRTY': 'Comments'
    #   'PPGXX_DIRTY': 'Untreated_PPGXX_Non_3rd_Person_Form'
    #   'SCIXX': 'Scientific_Name'
    #   'STA': 'Stative'
    # no human-readable name in original database
    #   1WEXX_DIRTY, 1WSXX_DIRTY, ARGXX_DIRTY, COGXX_DIRTY, ENGXX_DIRTY,
    #   LGXXX_DIRTY, MBXXX_DIRTY, PPXXX, ROOTX_DIRTY, RTGLX_DIRTY,
    #   RTGRX_DIRTY, SPGX_DIRTY, SUGRX_DIRTY, SUGSX_DIRTY, SUXEX_DIRTY,
    #   SUXSX_DIRTY, SUXXX_DIRTY, SYNXX, UNDXX_DIRTY, USEXX_DIRTY, XREFX
    field_converters = {
        'PUB_DEF': meaning_description,
        'PSHXX': phonetic_repr,
        'VARXX': variant,
        'SEMFX': semantic_domain,
        'ETYMX': partial(etymology, log),
        'POT': potential,
        'CMP': completive,
        'HAB': habitual,
        'FUT': future,
        'PRG': progressive,
        'CTF': counterfactual,
        'AND': andative,
        'SIMIL': similative,
        'SPRXX': spr,
        'ACT+X': more_active,
        'ACT-X': less_active,
        'PSPCP': pseudo_participle,
        'CAUSX': causative,
        'CNVRS': conversive,
        'CULTX': partial(cultural_notes, log),
        'PCPXX': participle,
        'PRF': perfect,
        'VERSX': versive,
        # FIXME: this seems to be defined as separate text entries
        'SBDXX': subordinator,
    }

    attribution = defaultdict(set)
    sense_fields = defaultdict(dict)
    for sense_id, field_id, text_id in sql_sense_fields:
        attribution[sense_id].update(text_attribution.get(text_id) or ())
        converter = field_converters.get(field_id, field_noop)
        for column, value in converter(text, text_id):
            if column in sense_fields[sense_id]:
                log.warn(f'sense_id {sense_id}: {field_id}: duplicate sense field')
            else:
                sense_fields[sense_id][column] = value

    def _has_meaning_description(sense_id, entry_id):
        if sense_fields[sense_id].get('Description'):
            return True
        else:
            log.error(
                f'sense {sense_id} (for entry {entry_id}):'
                ' dropped due to missing English meaning description')
            return False

    return [
        ChainMap(
            {
                'ID': sense_id,
                'Entry_ID': new_entry_id,
                'Attribution': sorted(attribution.get(sense_id) or ()),
            },
            sense_fields.get(sense_id) or {})
        for sense_id, entry_id in sql_senses
        if (new_entry_id := entry_id_map.get(entry_id))
        and _has_meaning_description(sense_id, entry_id)]


# FIXME: There Must Be a Better Way™
# I have like three maps around the same thing:
#
#  1. `FIELD_COLUMNS`
#  2. the list of converter function declarations above
#  3. `field_converters` inside of `collect_senses`
#
# The first two are constant, so they make sense in global scope.  The last
# depends on `args.log`, so it needs to be created inside of `makecldf`.
FIELD_COLUMNS = {
    'PUB_DEF': 'Meaning Description',
    'PSHXX': 'Phonetic',
    'VARXX': 'Variant',
    'SEMFX': 'Semantic Domain',
    'ETYMX': 'Etymology',
    'POT': 'Potential',
    'CMP': 'Completive',
    'HAB': 'Habitual',
    'FUT': 'Future',
    'PRG': 'Progressive',
    'CTF': 'Counterfactual',
    'AND': 'Andative',
    'SIMIL': 'Similative',
    'SPRXX': 'SPR',
    'ACT+X': 'More Active',
    'ACT-X': 'Less Active',
    'PSPCP': 'Pseudo Participle',
    'CAUSX': 'Causative',
    'CNVRS': 'Conversive',
    'CULTX': 'Cultural_Notes',
    'PCPXX': 'Participle',
    'PRF': 'Perfect',
    'VERSX': 'Versive',
    # FIXME: this seems to be defined as separate text entries
    'SBDXX': 'Subordinator',
}


ExampleAssoc = namedtuple('ExampleAssoc', 'example_id sense_ids field_ids')


def make_example(example_assoc, textvalues, attribution):
    # XXX: multiple values for the same language might mean different things...
    #  * example_id 3 has two alternative phrasings for the same Spanish
    #    translation.
    #  * example_id 75 has a Q–A dialogue, where the dialogue bits are split
    #    across different text values.
    pdlma = '; '.join(textvalues.get('jz_pdlma', ()))
    surface_form = '; '.join(textvalues.get('jz_pdlma_sur', ()))
    translation = '; '.join(textvalues.get('en', ()))
    spanish = '; '.join(textvalues.get('sp', ()))
    alfabeto_popular = '; '.join(textvalues.get('jz_ap', ()))
    primary = alfabeto_popular
    attribution = sorted(attribution or ())

    example = [
        ('ID', example_assoc.example_id),
        ('Language_ID', 'jzd'),
        ('Primary_Text', primary),
        ('Surface_Form_PDLMA', surface_form),
        ('Translated_Text', translation),
        ('alt_translation1', spanish),
        ('Sense_IDs', sorted(example_assoc.sense_ids)),
        ('Associated_Grammatical_Features', '; '.join(sorted(
            FIELD_COLUMNS[fid] for fid in example_assoc.field_ids))),
        ('PDLMA', pdlma),
        ('Attribution', attribution),
    ]
    return {k: v for k, v in example if v}


def collect_examples(
    sql_examples, sql_example_assocs, text, text_attribution, log,
):
    # This function assumes that `sql_examples` is sorted by example ID.
    grouped_rows = (
        (example_id, list(rows))
        for example_id, rows in groupby(sql_example_assocs, lambda r: r[0]))
    example_senses = {
        example_id: ExampleAssoc(
            example_id=example_id,
            sense_ids={sid for _, sid, _ in rows},
            field_ids={fid for _, _, fid in rows if fid})
        for example_id, rows in grouped_rows}

    def _valid_example(example):
        if not example.get('Primary_Text'):
            log.error('example {}: dropped due to missing primary text'.format(
                example['ID']))
            return False
        elif not example.get('Translated_Text'):
            log.error('example {}: missing English translation'.format(
                example['ID']))
            # TODO: set to False once we get more English translations
            return True
        else:
            return True

    examples = (
        make_example(
            example_senses[example_id],
            textvalues,
            text_attribution.get(text_id) or ())
        for example_id, text_id in sql_examples
        if (textvalues := text.get(text_id)))
    return list(filter(_valid_example, examples))


def collect_contributors(sql_contributors, entries, senses, examples):
    referenced_contributors = {
        contributor_id
        for entry in entries
        for contributor_id in entry.get('Attribution', ())}
    referenced_contributors.update(
        contributor_id
        for sense in senses
        for contributor_id in sense.get('Attribution', ()))
    referenced_contributors.update(
        contributor_id
        for example in examples
        for contributor_id in example.get('Attribution', ()))
    return [
        # TODO: location
        {'ID': contributor_id, 'Name': full_name}
        for contributor_id, full_name in sql_contributors
        if contributor_id in referenced_contributors]


def render_consonants(table):
    header = ''.join(f'<th>{cell}</th>' for cell in table[0])
    multirow = {'Plosive', 'Fricative', 'Affricate', 'kʷ', 'f', 'cu = kw'}
    formatted_rows = []
    multirow_indexes = set()
    prev_multirow_indexes = set()
    for row in islice(table, 1, None):
        multirow_indexes = {i for i, cell in enumerate(row) if cell in multirow}
        formatted_rows.append(''.join(
            f'<td rowspan="2">{cell}</td>' if i in multirow_indexes else f'<td>{cell}</td>'
            for i, cell in enumerate(row)
            if i not in prev_multirow_indexes))
        prev_multirow_indexes = multirow_indexes
    return '<table class="table table-bordered">\n<tr>{}</tr>\n{}\n</table>'.format(
        header,
        '\n'.join(f'<tr>{row}</tr>' for row in formatted_rows))


def render_symbols(symbols, language):
    header = '<tr><th>{}</th><th>{}</th></tr>'.format(
        'Símbolo' if language == 'sp' else 'Symbol',
        'Descripción' if language == 'sp' else 'Description')
    formatted_rows = []
    multirow = False
    for row in symbols:
        desc = row['Spanish'] if language == 'sp' else row['English']
        if row['Symbol'] == '()':
            multirow = True
            formatted_rows.append(f'<tr><td rowspan="2">()</td><td>{desc}</td></tr>')
        elif multirow:
            multirow = False
            formatted_rows.append(f'<tr><td>{desc}</td></tr>')
        else:
            symb = row['Symbol']
            formatted_rows.append(f'<tr><td>{symb}</td><td>{desc}</td></tr>')
    return '<table class="table table-bordered">\n{}\n{}\n</table>'.format(
        header,
        '\n'.join(formatted_rows))


def render_pos_table(pos_descriptions, language):
    header = '<tr><th>{}</th><th>{}</th></tr>'.format(
        'Parte de la Oración' if language == 'sp' else 'Part of Speech',
        'Descripción' if language == 'sp' else 'Description')
    rows = '\n'.join(
        '<tr><td>{}</td><td>{}</td></tr>'.format(
            row['Part of speech'],
            row['sp'] if language == 'sp' else row['en'])
        for row in pos_descriptions)
    return f'<table class="table table-bordered">\n{header}\n{rows}\n</table>'


def render_addinfo_table(pos_descriptions, language):
    header = '<tr><th>{}</th><th>{}</th></tr>'.format(
        'Parte de la Oración' if language == 'sp' else 'Part of Speech',
        'Descripción' if language == 'sp' else 'Description')
    rows = '\n'.join(
        '<tr><td>{}</td><td>{}</td></tr>'.format(
            row['Part of speech'],
            row['sp'] if language == 'sp' else row['en'])
        for row in pos_descriptions)
    return f'<table class="table table-bordered">\n{header}\n{rows}\n</table>'


def render_verb_classes_table(verb_classes, language):
    header = '<tr><th>{}</th><th>{}</th></tr>'.format(
        'Clase Verbale' if language == 'sp' else 'Verb Class',
        'Descripción' if language == 'sp' else 'Description')
    rows = '\n'.join(
        '<tr><td>{}</td><td>{}</td></tr>'.format(
            row['Verb Class'],
            row['sp'] if language == 'sp' else row['en'])
        for row in verb_classes)
    return f'<table class="table table-bordered">\n{header}\n{rows}\n</table>'


def render_semdom_table(rows):
    it = iter(rows)
    header = '<tr>{}</tr>'.format(''.join(
        f'<th>{cell.strip()}</th>' for cell in next(it)))
    rows = '\n'.join(
        '<tr>{}</tr>'.format(''.join(
            f'<td>{cell.strip()}</td>' for cell in row))
        for row in it)
    return f'<table class="table table-bordered">\n{header}\n{rows}\n</table>'


def render_sound_symbolism_table(rows, language):
    next_is_header = True
    Notation = namedtuple('Notation', 'description pdlma ipa')
    categories = {}
    category = None
    for row in rows:
        if next_is_header:
            assert row[1] == 'PDLMA'
            assert 'IPA' in row[2]
            next_is_header = False
            category = row[0]
            categories[category] = []
        elif not row[0].strip():
            next_is_header = True
        else:
            categories[category].append(Notation(
                description=' '.join(row[0].strip().split()),
                pdlma=' '.join(row[1].strip().split()),
                ipa=' '.join(row[2].strip().split())))
    header = '<tr><th>{}</th><th>{}</th><th>PDLMA</th><th>IPA, ExtIPA</th></tr>'.format(
        'Categoría' if language == 'sp' else 'Category',
        'Descripción' if language == 'sp' else 'Description')
    rows = '\n'.join(
        '<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>'.format(
            category if i == 0 else '',
            elem.description,
            elem.pdlma,
            elem.ipa)
        for category, elems in categories.items()
        for i, elem in enumerate(elems))
    return f'<table class="table table-bordered">\n{header}\n{rows}\n</table>'


def get_parameters_for_intro_template(
    entries, contributors, consonant_inventory, orthography, symbols,
    pos_descriptions, verb_classes, additional_info, intro_semdoms,
    intro_notations, language='en',
):
    used_pos_tags = {
        tag
        for entry in entries
        for tag in (entry.get('Part_Of_Speech'), entry.get('Additional_Information'))
        if tag}
    intro_addinfo_used = [
        row
        for row in additional_info
        if row['Part of speech'] in used_pos_tags]
    pos_counts = Counter(
        pos
        for row in entries
        for pos in re.split(r'\s*,\s*', row.get('Part_Of_Speech') or ''))
    underived_adj = sum(
        1
        for row in entries
        for pos in re.split(r'\s*,\s*', row.get('Part_Of_Speech'))
        if pos == 'a'
        and (not (narrow := row.get('Additional_Information')) or narrow == 'a:ctf'))
    derived_adj = sum(
        1
        for row in entries
        for pos in re.split(r'\s*,\s*', row.get('Additional_Information'))
        if pos != 'a:ctf' and pos.startswith('a:'))
    return {
        'entries': len(entries),
        'nouns': sum(
            count
            for pos, count in pos_counts.items()
            if re.match('s|nn?:', pos)),
        'verbs': pos_counts['v'],
        'underived_adjectives': underived_adj,
        'derived_adjectives': derived_adj,
        'contributors': '<table class="table table-nonfluid table-bordered">\n{}\n</table>'.format(
            '\n'.join(
                '  <tr><td>{}</td><td>{}</td></tr>'.format(row['ID'], row['Name'])
                for row in contributors)),
        'consonants': render_consonants(consonant_inventory),
        'orthography': render_consonants(orthography),
        'symbols': render_symbols(symbols, language),
        'part_of_speech': render_pos_table(pos_descriptions, language),
        'additional_info': render_addinfo_table(intro_addinfo_used, language),
        'verb_classes': render_verb_classes_table(verb_classes, language),
        'semantic_domains': render_semdom_table(intro_semdoms),
        'sound_symbolism': render_sound_symbolism_table(intro_notations, language),
    }


class Dataset(BaseDataset):
    dir = pathlib.Path(__file__).parent
    id = "juchitanzapotec"

    def cldf_specs(self):  # A dataset must declare all CLDF sets it creates.
        return CLDFSpec(
            dir=self.cldf_dir,
            module='Dictionary',
            metadata_fname='cldf-metadata.json')

    def cmd_download(self, _args):
        """Download files to the raw/ directory. You can use helpers methods of `self.raw_dir`, e.g.

        >>> self.raw_dir.download(url, fname)
        """
        self.etc_dir.xlsx2csv('intro-tables.xlsx', self.etc_dir / 'intro-tables')

    def query(self, query):
        db = sqlite3.connect(self.raw_dir / 'jzd.dictionaria.sqlite')
        try:
            cu = db.cursor()
            yield from cu.execute(query)
        finally:
            db.close()

    def cmd_makecldf(self, args):
        """Convert the raw data to a CLDF dataset.

        >>> args.writer.objects['LanguageTable'].append(...)
        """
        # read data

        md = self.etc_dir.read_json('md.json')
        properties = md.get('properties') or {}
        language_name = md['language']['name']
        language_id = 'jzd'
        isocode = md['language']['isocode']
        glottocode = md['language']['glottocode']

        # # reenable should we get media files
        # if (self.etc_dir / 'cdstar.json').exists():
        #     media_catalog = self.etc_dir.read_json('cdstar.json')
        # else:
        #     media_catalog = {}

        intro_template_en = Template(
            self.etc_dir.joinpath('intro-template-en.md')
            .read_text(encoding='utf-8'))
        intro_template_sp = Template(
            self.etc_dir.joinpath('intro-template-sp.md')
            .read_text(encoding='utf-8'))

        table_dir = self.etc_dir / 'intro-tables'
        consonant_inventory_en = [
            row
            for row in table_dir.read_csv('T03ConsonantalInventory-en.csv')
            if any(row)]
        consonant_inventory_sp = [
            row
            for row in table_dir.read_csv('T03ConsonantalInventory-sp.csv')
            if any(row)]
        orthography_en = [
            row
            for row in table_dir.read_csv('T04Orthography-en.csv')
            if any(row)]
        orthography_sp = [
            row
            for row in table_dir.read_csv('T04Orthography-sp.csv')
            if any(row)]
        symbols = list(table_dir.read_csv('T06Symbols.csv', dicts=True))
        pos_descriptions = list(table_dir.read_csv(
            'T07PartofSpeechcategories.csv', dicts=True))
        verb_classes = list(table_dir.read_csv('T11VerbClasses.csv', dicts=True))
        intro_addinfo = list(table_dir.read_csv('T08AddInfo.csv', dicts=True))
        intro_semdoms_en = list(table_dir.read_csv('T12Semantic-en.csv'))
        intro_semdoms_sp = list(table_dir.read_csv('T12Semantic-sp.csv'))
        intro_notations_en = list(table_dir.read_csv('T13SoundSymb-en.csv'))
        intro_notations_sp = list(table_dir.read_csv('T13SoundSymb-sp.csv'))

        sql_text_values = self.query(
            'SELECT text_id, language_id, content FROM textvalue')
        text = collect_text_values(sql_text_values)

        sql_text_attribution = self.query(
            'SELECT text_value_id, contributor_id FROM textvalue_contributor')
        text_attribution = collect_text_attribution(sql_text_attribution)

        sql_entry_attribution = self.query(
            'SELECT entry_id, contributor_id FROM entry_contributor')
        entry_attribution = collect_entry_attribution(sql_entry_attribution)

        # # might need that again
        # sql_pos_tags = self.query('SELECT pos_id, pos_text_id FROM pos')
        # pos_tags = get_pos_descriptions(text, sql_pos_tags, args.log)
        sql_pos_parents = self.query('SELECT pos_id, parent_pos_id FROM pos')
        pos_graph = get_pos_graph(sql_pos_parents)

        sql_entries = self.query(
            'SELECT entry_id, headword_text_id, pos_id, HEX(uuid_toolbox)'
            ' FROM entry')
        entries, entry_id_map = collect_entries(
            sql_entries, text, language_id, pos_graph,
            entry_attribution, args.log)

        sql_sense_fields = self.query(
            'SELECT sense_id, field_id, text_id FROM sense_field')
        sql_senses = self.query('SELECT sense_id, entry_id FROM sense')
        senses = collect_senses(
            sql_senses, sql_sense_fields, entry_id_map, text, text_attribution,
            args.log)

        # XXX: The `sense_field_example` table lets you tie the examples
        # directly to sense fields.  This is more granular than what we
        # support, so I'm just attaching these directly to the sense itself.
        sql_example_assocs = self.query(
            'SELECT example_id, sense_id, field_id FROM sense_field_example'
            ' UNION ALL'
            " SELECT example_id, sense_id, NULL FROM sense_example"
            ' ORDER BY example_id')
        sql_examples = self.query('SELECT example_id, text_id FROM example')
        examples = collect_examples(
            sql_examples, sql_example_assocs, text, text_attribution, args.log)

        sql_contributors = self.query(
            'SELECT contributor_id, full_name'
            ' FROM contributor'
            ' ORDER BY contributor_id')
        contributors = collect_contributors(
            sql_contributors, entries, senses, examples)

        media = []

        # cldf schema

        # NOTE: This relies on pydictionaria ignoring existing columns
        args.writer.cldf.add_columns(
            'EntryTable',
            {'name': 'Attribution',
             'required': False,
             'datatype': 'string',
             'dc:extent': 'multivalued',
             'separator': ';'})
        args.writer.cldf.add_columns(
            'SenseTable',
            {'name': 'Attribution',
             'required': False,
             'datatype': 'string',
             'dc:extent': 'multivalued',
             'separator': ';'})
        args.writer.cldf.add_component(
            'ExampleTable',
            {'name': 'Attribution',
             'required': False,
             'datatype': 'string',
             'dc:extent': 'multivalued',
             'separator': ';'})

        sfm2cldf.make_cldf_schema(
            args.writer.cldf, properties,
            entries, senses, examples, media)

        sfm2cldf.attach_column_titles(args.writer.cldf, properties)

        # XXX: Add column for the role (e.g. 'Knowledge Contributor')?
        args.writer.cldf.add_table(
            'contributors.csv',
            'http://cldf.clld.org/v1.0/terms.rdf#id',
            'http://cldf.clld.org/v1.0/terms.rdf#name',
            'Location')
        args.writer.cldf.add_foreign_key(
            'EntryTable', 'Attribution', 'contributors.csv', 'ID')
        args.writer.cldf.add_foreign_key(
            'SenseTable', 'Attribution', 'contributors.csv', 'ID')

        entries = sfm2cldf.ensure_required_columns(
            args.writer.cldf, 'EntryTable', entries, args.log)
        senses = sfm2cldf.ensure_required_columns(
            args.writer.cldf, 'SenseTable', senses, args.log)
        examples = sfm2cldf.ensure_required_columns(
            args.writer.cldf, 'ExampleTable', examples, args.log)
        media = sfm2cldf.ensure_required_columns(
            args.writer.cldf, 'MediaTable', media, args.log)

        entries = sfm2cldf.remove_senseless_entries(
            senses, entries, args.log)

        # Drop references to senses that have been tossed out.
        sense_ids = {s['ID'] for s in senses}
        for example in examples:
            example['Sense_IDs'] = [
                sid for sid in example['Sense_IDs'] if sid in sense_ids]

        # output

        intro_params_en = get_parameters_for_intro_template(
            entries, contributors, consonant_inventory_en, orthography_en,
            symbols, pos_descriptions, verb_classes, intro_addinfo,
            intro_semdoms_en, intro_notations_en, 'en')
        intro_params_sp = get_parameters_for_intro_template(
            entries, contributors, consonant_inventory_sp, orthography_sp,
            symbols, pos_descriptions, verb_classes, intro_addinfo,
            intro_semdoms_sp, intro_notations_sp, 'sp')
        # hand-written values from the original pdf
        default_params = {
            'entries': 9602,
            'nouns': 2908,
            'verbs': 2669,
            'adjectives': 251,
        }
        with open(self.raw_dir / 'intro.md', 'w', encoding='utf-8') as f:
            f.write('## Diidxaza–Spanish–English Dictionary\n\n')
            f.write('Para la introducción en su versión en español, pulse ')
            f.write('[aquí](#diccionario-diidxaza-castellano-ingles).\n\n')
            f.write(intro_template_en.substitute(
                ChainMap(intro_params_en, default_params)))
            f.write('\n<a id="diccionario-diidxaza-castellano-ingles"></a>\n')
            f.write('## Diccionario Diidxaza–Castellano–Inglés\n\n')
            f.write(intro_template_sp.substitute(
                ChainMap(intro_params_sp, default_params)))

        args.writer.cldf.properties['dc:creator'] = sfm2cldf.format_authors(
            md.get('authors') or ())

        language = {
            'ID': language_id,
            'Name': language_name,
            'ISO639P3code': isocode,
            'Glottocode': glottocode,
        }
        args.writer.objects['LanguageTable'] = [language]

        args.writer.objects['EntryTable'] = entries
        args.writer.objects['SenseTable'] = senses
        args.writer.objects['ExampleTable'] = examples
        args.writer.objects['MediaTable'] = media
        args.writer.objects['contributors.csv'] = contributors
