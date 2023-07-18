from collections import ChainMap
from functools import partial
import pathlib
import sqlite3

from cldfbench import CLDFSpec, Dataset as BaseDataset
from csvw.utils import slug

from pybtex.database import parse_string
from pydictionaria import sfm2cldf


def field_noop(text, text_id):
    # function intentionally left blank
    return ()


def meaning_description(text, text_id):
    # XXX: some senses also have a `jz_ap` description.
    yield 'Description', '; '.join(text[text_id]['en'])
    if 'sp' in text[text_id]:
        yield 'alt_translation1', '; '.join(text[text_id]['sp'])


def etymology(log, text, text_id):
    assert len(text[text_id]) == 2, ', '.join(text[text_id])
    if len(text[text_id]['jz_pdlma']) != 1:
        log.warn(
            'ETYMX: text_id {}:'
            ' expecting exactly one text value for jz_pdlma: {}'.format(
                text_id,
                text[text_id]['jz_pdlma']))
    elif len(text[text_id]['sp']) != 1:
        log.warn(
            'ETYMX: text_id {}:'
            ' expecting exactly one text value for sp: {}'.format(
                text_id,
                text[text_id]['sp']))
    else:
        val = '; '.join(
            '{} ‘{}’'.format(old_form, description)
            for old_form, description in zip(
                text[text_id]['jz_pdlma'],
                text[text_id]['sp']))
        yield 'Etymology', val


def simple_field(column_name, language_id, text, text_id):
    assert len(text[text_id]) == 1, ', '.join(text[text_id])
    yield column_name, '; '.join(text[text_id][language_id])


def translated_field(column_name, text, text_id):
    jz_pdlma = '; '.join(text[text_id]['jz_pdlma'])
    en = '; '.join(text[text_id].get('en', ()))
    sp = '; '.join(text[text_id].get('sp', ()))
    if en and sp:
        val = '{} ‘{}’ / ‘{}’'.format(jz_pdlma, en, sp)
    elif en or sp:
        val = '{} ‘{}’'.format(jz_pdlma, en or sp)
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
similative = partial(simple_field, 'Similative', 'jz_pdlma')
spr = partial(simple_field, 'SPR', 'jz_pdlma')
more_active = partial(translated_field, 'More_Active')
less_active = partial(translated_field, 'Less_Active')
participle = partial(translated_field, 'Participle')
pseudo_participle = partial(translated_field, 'Pseudo_Participle')
# XXX: maybe this should be a proper array field?
subordinator = partial(simple_field, 'Subordinator', 'jz_pdlma')


class EntryIDMaker:
    def __init__(self):
        self._previous = set()

    def make_id(self, original_id):
        normalised = slug(original_id)
        new_id = normalised
        no = 1
        while new_id in self._previous:
            no += 1
            new_id = '{}-{}'.format(normalised, no)
        self._previous.add(new_id)
        return new_id


def make_example(example_id, textvalues, senses):
    # XXX: multiple values for the same language might mean different things...
    #  * example_id 3 has two alternative phrasings for the same Spanish
    #    translation.
    #  * example_id 75 has a Q–A dialogue, where the dialogue bits are split
    #    across different text values.
    pdlma = ' / '.join(textvalues.get('jz_pdlma', ()))
    surface_form = ' / '.join(textvalues.get('jz_pdlma_sur', ()))
    primary = pdlma or surface_form
    translation = ' / '.join(textvalues.get('en', ()))
    spanish = ' / '.join(textvalues.get('sp', ()))
    alfabeto_popular = ' / '.join(textvalues.get('jz_ap', ()))

    example = [
        ('ID', example_id),
        ('Language_ID', 'jzd'),
        ('Primary_Text', primary),
        ('Surface_Form_PDLMA', surface_form),
        ('Translated_Text', translation),
        ('alt_translation1', spanish),
        ('Sense_IDs', sorted(senses)),
        # XXX: At the time of writing there aren't any alfabeto popular
        # transcriptions yet.
        ('Alfabeto_Popular', alfabeto_popular),
    ]
    return {k: v for k, v in example if v}


class Dataset(BaseDataset):
    dir = pathlib.Path(__file__).parent
    id = "juchitanzapotec"

    def cldf_specs(self):  # A dataset must declare all CLDF sets it creates.
        return CLDFSpec(
            dir=self.cldf_dir,
            module='Dictionary',
            metadata_fname='cldf-metadata.json')

    def cmd_download(self, args):
        """
        Download files to the raw/ directory. You can use helpers methods of `self.raw_dir`, e.g.

        >>> self.raw_dir.download(url, fname)
        """
        pass

    def query(self, sql):
        db = sqlite3.connect(self.raw_dir / 'jzd.dictionaria.20240608.sqlite')
        try:
            cu = db.cursor()
            for record in cu.execute(sql):
                yield record
        finally:
            db.close()

    def cmd_makecldf(self, args):
        """
        Convert the raw data to a CLDF dataset.

        >>> args.writer.objects['LanguageTable'].append(...)
        """

        # read data

        md = self.etc_dir.read_json('md.json')
        properties = md.get('properties') or {}
        juchitan_zapotec_name = md['language']['name']
        juchitan_zapotec_id = 'jzd'
        # isocode = md['language']['isocode']
        glottocode = md['language']['glottocode']

        if (self.raw_dir / 'sources.bib').exists():
            sources = parse_string(self.raw_dir.read('sources.bib'), 'bibtex')
        else:
            sources = None

        if (self.etc_dir / 'cdstar.json').exists():
            media_catalog = self.etc_dir.read_json('cdstar.json')
        else:
            media_catalog = {}

        text = {}
        sql = 'SELECT text_id, language_id, content FROM textvalue'
        for text_id, language_id, content in self.query(sql):
            if text_id not in text:
                text[text_id] = {}
            if language_id not in text[text_id]:
                text[text_id][language_id] = []
            text[text_id][language_id].append(content)

        def _get_pos_text(pos_id, text_id):
            pos = text.get(text_id, {}).get('en')
            if pos:
                assert len(pos) == 1
                return pos[0]
            else:
                args.log.warn(
                    'pos_id {}: no English PoS tag found'.format(pos_id))
                return pos_id

        sql = 'SELECT pos_id, pos_text_id FROM pos'
        pos_tags = {
            pos_id: _get_pos_text(pos_id, text_id)
            for pos_id, text_id in self.query(sql)}

        entries = []
        entry_id_map = {}
        id_maker = EntryIDMaker()
        sql = (
            'SELECT entry_id, headword_text_id, pos_id, HEX(uuid_toolbox)'
            ' FROM entry')
        for entry_id, headword_text_id, pos_id, uuid_toolbox in self.query(sql):
            new_id = id_maker.make_id(entry_id)
            entry_id_map[entry_id] = new_id
            headwords = text[headword_text_id]['jz_pdlma']
            assert len(headwords) == 1
            alfabetos_populares = text[headword_text_id]['jz_ap']
            assert len(alfabetos_populares) == 1
            entries.append({
                'ID': new_id,
                'Language_ID': juchitan_zapotec_id,
                'Headword': headwords[0],
                'Part_Of_Speech': pos_tags[pos_id],
                'Alfabeto_Popular': alfabetos_populares[0],
                'Toolbox_UUID': uuid_toolbox,
            })

        # no values in current sample:
        # 'SCIXX': 'Scientific_Name'
        # 'CULTX': 'Cultural notes'
        # 'STA': 'Stative'
        # 'PRF': 'Perfect'
        # 'PPGXX_DIRTY': 'Untreated_PPGXX_Non_3rd_Person_Form'
        # 'VERSX': 'Versive'
        # 'CNVRS': 'Conversive'
        # 'CAUSX': 'Causative'
        field_converters = {
            'PUB_DEF': meaning_description,
            'PSHXX': phonetic_repr,
            'VARXX': variant,
            'SEMFX': semantic_domain,
            'ETYMX': partial(etymology, args.log),
            'POT': potential,
            'HAB': habitual,
            'CMP': completive,
            'FUT': future,
            'PRG': progressive,
            'CTF': counterfactual,
            'AND': andative,
            'SIMIL': similative,
            'SPRXX': spr,
            'ACT+X': more_active,
            'ACT-X': less_active,
            'PSPCP': pseudo_participle,
            # FIXME: this seems to be defined as separate text entries
            'SBDXX': subordinator,
        }

        sense_fields = {}
        sql = 'SELECT sense_id, field_id, text_id FROM sense_field'
        for sense_id, field_id, text_id in self.query(sql):
            converter = field_converters.get(field_id, field_noop)
            for column, value in converter(text, text_id):
                if sense_id not in sense_fields:
                    sense_fields[sense_id] = {}
                if column in sense_fields[sense_id]:
                    args.log.warn(
                        'sense_id {}: {}: duplicate sense field'.format(
                            sense_id, field_id))
                else:
                    sense_fields[sense_id][column] = value

        sql = 'SELECT sense_id, entry_id FROM sense'
        senses = [
            ChainMap(
                {'ID': sense_id, 'Entry_ID': entry_id_map[entry_id]},
                sense_fields.get(sense_id) or {})
            for sense_id, entry_id in self.query(sql)]

        example_senses = {}
        sql = 'SELECT sense_id, example_id FROM sense_example'
        for sense_id, example_id in self.query(sql):
            if example_id not in example_senses:
                example_senses[example_id] = set()
            example_senses[example_id].add(sense_id)
        # XXX: This table lets you tie the examples directly to sense fields.
        # This is more granular than what we support, so I'm just attaching
        # these directly to the sense itself.
        sql = 'SELECT sense_id, example_id FROM sense_field_example'
        for sense_id, example_id in self.query(sql):
            if example_id not in example_senses:
                example_senses[example_id] = set()
            example_senses[example_id].add(sense_id)

        sql = 'SELECT example_id, text_id FROM example'
        examples = [
            make_example(example_id, text[text_id], example_senses[example_id])
            for example_id, text_id in self.query(sql)]

        media = []

        # cldf schema

        sfm2cldf.make_cldf_schema(
            args.writer.cldf, properties,
            entries, senses, examples, media)

        sfm2cldf.attach_column_titles(args.writer.cldf, properties)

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

        if sources:
            args.writer.cldf.add_sources(sources)
        args.writer.cldf.properties['dc:creator'] = sfm2cldf.format_authors(
            md.get('authors') or ())

        language = {
            'ID': juchitan_zapotec_id,
            'Name': juchitan_zapotec_name,
            # 'ISO639P3code': isocode,
            'Glottocode': glottocode,
        }
        args.writer.objects['LanguageTable'] = [language]

        args.writer.objects['EntryTable'] = entries
        args.writer.objects['SenseTable'] = senses
        args.writer.objects['ExampleTable'] = examples
        args.writer.objects['MediaTable'] = media
