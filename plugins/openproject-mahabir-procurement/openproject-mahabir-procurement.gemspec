# frozen_string_literal: true

$LOAD_PATH.push File.expand_path("lib", __dir__)
require "open_project/mahabir_procurement/version"

Gem::Specification.new do |spec|
  spec.name = "openproject-mahabir-procurement"
  spec.version = OpenProject::MahabirProcurement::VERSION
  spec.authors = ["Mahabir International"]
  spec.summary = "OpenProject entry point for the isolated procurement service"
  spec.description = "Adds procurement UI without storing procurement records in OpenProject."
  spec.license = "GPL-3.0-only"
  spec.files = Dir["{app,config,frontend,lib}/**/*"] + %w[README.md package.json]
end

