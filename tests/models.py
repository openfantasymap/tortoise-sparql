"""Test models for the tortoise-sparql test suite."""

from tortoise import fields
from tortoise.models import Model


class Author(Model):
    id = fields.IntField(pk=True)
    name = fields.CharField(max_length=100)
    email = fields.CharField(max_length=200, null=True)
    age = fields.IntField(null=True)

    class Meta:
        table = "author"


class Book(Model):
    id = fields.IntField(pk=True)
    title = fields.CharField(max_length=200)
    author = fields.ForeignKeyField("models.Author", related_name="books", null=True)
    published = fields.BooleanField(default=False)

    class Meta:
        table = "book"
