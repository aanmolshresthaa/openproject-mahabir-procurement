# frozen_string_literal: true

require_relative "lib/open_project/mahabir_procurement/version"

Gem::Specification.new do |spec|
  spec.name = "openproject-mahabir-procurement"
  spec.version = OpenProject::MahabirProcurement::VERSION
  spec.authors = ["Mahabir International"]
  spec.homepage = "https://github.com/Notblup/openproject-mahabir-procurement"
  spec.summary = "Production foundation for Mahabir procurement integration"
  spec.description = "An empty OpenProject Rails engine and Angular module. " \
                     "Requires OpenProject core to run."
  spec.license = "GPL-3.0-only"
  spec.require_paths = ["lib"]
  spec.files = Dir.chdir(__dir__) do
    Dir["{lib,frontend}/**/*"].select { |path| File.file?(path) } +
      %w[README.md CHANGELOG.md LICENSE.md package.json]
  end
end
